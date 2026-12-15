"""Driver do Pix pelo Santander — API Pix no padrão do Banco Central.

O Santander não passa cartão por aqui: este driver só gera e acompanha Pix.
Por isso ele vive num provedor à parte (`ProvedorPagamento.santander()`),
ao lado do adquirente padrão, e `cobrar_pix` escolhe quem gera o código
com `ProvedorPagamento.para_pix()`.

O que separa o Santander dos outros drivers:

* **Duas chaves na porta.** OAuth `client_credentials` (Client ID e Client
  Secret do Portal do Desenvolvedor) **e** certificado digital da empresa
  (mTLS). Sem o certificado o banco recusa a conexão antes de ler o token.
  O certificado e a chave ficam no banco de dados, em PEM; a cada chamada
  vão para arquivos temporários, porque é assim que o `requests` os aceita,
  e somem logo em seguida.
* **Padrão do Banco Central.** Os caminhos são os da API Pix do BCB:
  `PUT /cob/{txid}` cria a cobrança imediata, `GET /cob/{txid}` consulta,
  `PUT /pix/{e2eid}/devolucao/{id}` devolve e `PUT /webhook/{chave}`
  cadastra o endereço de aviso. Quem escolhe o `txid` é a loja (26 a 35
  letras e números).
* **O aviso não carrega a verdade.** O banco avisa no endereço cadastrado
  (`.../pix`) com o `txid`; a loja confirma consultando a cobrança com as
  próprias credenciais antes de dar o pedido como pago.

Os endereços (homologação e produção) ficam no cadastro do provedor, para
trocar sem deploy caso o banco informe outros.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import uuid
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal

import requests
from django.utils import timezone

from .base import ErroGateway, GatewayBase, ResultadoPagamento

ENDPOINTS = {
    "cob": "/cob/{txid}",
    "pix": "/pix/{e2e}",
    "devolucao": "/pix/{e2e}/devolucao/{id}",
    "webhook": "/webhook/{chave}",
}

# status da cobrança (BCB) -> status do Pagamento
MAPA_COB = {
    "ATIVA": "pendente",
    "CONCLUIDA": "pago",
    "REMOVIDA_PELO_USUARIO_RECEBEDOR": "cancelado",
    "REMOVIDA_PELO_PSP": "cancelado",
}

# status da devolução (BCB)
DEVOLUCAO_OK = {"EM_PROCESSAMENTO", "DEVOLVIDO"}


def novo_txid() -> str:
    """26 a 35 caracteres [a-zA-Z0-9]. 32 aqui: prefixo da loja + aleatório."""
    return ("AGRO" + uuid.uuid4().hex)[:32]


def _so_digitos(texto) -> str:
    return re.sub(r"\D", "", str(texto or ""))


class SantanderGateway(GatewayBase):
    codigo = "santander"
    # o devedor é opcional na cobrança imediata: Pix sem CPF sai
    exige_documento = False

    # ------------------------------------------------------------- infra
    @property
    def base_url(self):
        return self.provedor.santander_base_url

    @contextmanager
    def _certificado(self):
        """Certificado e chave em arquivos temporários, só durante a chamada."""
        pasta = tempfile.mkdtemp(prefix="santander-")
        cert = os.path.join(pasta, "cert.pem")
        chave = os.path.join(pasta, "chave.pem")
        try:
            for caminho, conteudo in (
                (cert, self.provedor.santander_certificado),
                (chave, self.provedor.santander_chave_privada),
            ):
                with open(caminho, "w", encoding="utf-8") as arq:
                    arq.write((conteudo or "").strip() + "\n")
                os.chmod(caminho, 0o600)
            yield (cert, chave)
        finally:
            for caminho in (cert, chave):
                try:
                    os.remove(caminho)
                except OSError:
                    pass
            try:
                os.rmdir(pasta)
            except OSError:
                pass

    def _token(self) -> str:
        """Token OAuth em cache no próprio provedor até perto de expirar."""
        provedor = self.provedor
        if provedor.token_valido:
            return provedor.access_token
        dados = {
            "grant_type": "client_credentials",
            "client_id": provedor.santander_client_id,
            "client_secret": provedor.santander_client_secret,
        }
        with self._certificado() as cert:
            try:
                resposta = requests.post(
                    provedor.santander_token_url,
                    data=dados,
                    headers={"Accept": "application/json", "User-Agent": "AgroCampo/1.0"},
                    cert=cert,
                    timeout=provedor.timeout_segundos,
                )
            except requests.exceptions.SSLError as exc:
                raise ErroGateway(
                    "O banco recusou o certificado digital. Confira se é o "
                    "certificado cadastrado no Portal do Desenvolvedor Santander.",
                    codigo="certificado",
                ) from exc
            except requests.RequestException as exc:
                raise ErroGateway(f"Falha de comunicação com o Santander: {exc}") from exc
        corpo = self._json(resposta)
        token = corpo.get("access_token") if isinstance(corpo, dict) else None
        if resposta.status_code >= 400 or not token:
            raise ErroGateway(
                "O Santander não aceitou o Client ID e o Client Secret.",
                codigo="credenciais",
                resposta=self._mascarar(corpo if isinstance(corpo, dict) else {}),
                http_status=resposta.status_code,
            )
        validade = int(corpo.get("expires_in") or 300)
        provedor.access_token = token
        # um minuto de folga para o token não vencer no meio da chamada
        provedor.access_token_expira_em = timezone.now() + timedelta(
            seconds=max(validade - 60, 30)
        )
        provedor.save(update_fields=["access_token", "access_token_expira_em"])
        return token

    def _chamar(self, metodo, caminho, payload=None):
        url = f"{self.base_url}{caminho}"
        token = self._token()
        with self._certificado() as cert, self._Cronometro() as crono:
            try:
                resposta = requests.request(
                    metodo,
                    url,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                        "User-Agent": "AgroCampo/1.0",
                    },
                    data=json.dumps(payload) if payload is not None else None,
                    cert=cert,
                    timeout=self.provedor.timeout_segundos,
                )
            except requests.RequestException as exc:
                raise ErroGateway(f"Falha de comunicação com o Santander: {exc}") from exc
        if resposta.status_code == 401:
            # token revogado antes da hora: a próxima chamada pede outro
            self.provedor.access_token = ""
            self.provedor.access_token_expira_em = None
            self.provedor.save(update_fields=["access_token", "access_token_expira_em"])
        return resposta.status_code, self._json(resposta), crono.ms, url

    @staticmethod
    def _json(resposta):
        try:
            corpo = resposta.json()
        except ValueError:
            return {"texto": (resposta.text or "")[:500]}
        return corpo if isinstance(corpo, dict) else {"lista": corpo}

    @staticmethod
    def _erros(corpo) -> str:
        """Formato de erro do BCB: title/detail/violacoes."""
        if not isinstance(corpo, dict):
            return ""
        partes = [str(corpo.get("title") or ""), str(corpo.get("detail") or "")]
        for violacao in corpo.get("violacoes") or []:
            if isinstance(violacao, dict):
                partes.append(f"{violacao.get('propriedade', '')}: {violacao.get('razao', '')}")
        return " · ".join(p for p in partes if p) or str(corpo.get("texto", ""))[:200]

    def _resultado_cob(self, http, corpo, ms, url, txid) -> ResultadoPagamento:
        status_bcb = str(corpo.get("status", "")) if isinstance(corpo, dict) else ""
        sucesso = http < 400 and bool(status_bcb)
        e2e = ""
        pix = corpo.get("pix") if isinstance(corpo, dict) else None
        if isinstance(pix, list) and pix and isinstance(pix[0], dict):
            e2e = str(pix[0].get("endToEndId", ""))
        return ResultadoPagamento(
            sucesso=sucesso,
            status=MAPA_COB.get(status_bcb, "recusado" if not sucesso else "pendente"),
            # o txid é escolhido pela loja: vale o nosso, não o eco do banco
            referencia_externa=txid,
            mensagem="" if sucesso else self._erros(corpo),
            codigo_retorno=status_bcb or str(http),
            pix_qrcode=str(corpo.get("pixCopiaECola", "")),
            pix_e2e_id=e2e,
            bruto=corpo,
            http_status=http,
            endpoint=url,
            duracao_ms=ms,
        )

    # --------------------------------------------------------------- pix
    def _devedor(self, pagamento):
        """CPF e nome vão juntos ou não vão (regra do BCB)."""
        pedido = pagamento.pedido
        usuario = getattr(pedido, "usuario", None)
        cpf = _so_digitos(getattr(usuario, "cpf", ""))
        nome = (getattr(pedido, "nome_cliente", "") or "").strip()
        if len(cpf) == 11 and nome:
            return {"cpf": cpf, "nome": nome[:200]}
        return None

    def criar_pix(self, pagamento):
        txid = novo_txid()
        expira = int(self.provedor.pix_expira_em_minutos) * 60
        payload = {
            "calendario": {"expiracao": expira},
            "valor": {"original": f"{Decimal(pagamento.valor):.2f}"},
            "chave": self.provedor.santander_pix_chave.strip(),
            "solicitacaoPagador": f"Pedido {pagamento.pedido.numero} - Agrocampo"[:140],
        }
        devedor = self._devedor(pagamento)
        if devedor:
            payload["devedor"] = devedor
        http, corpo, ms, url = self._chamar("PUT", ENDPOINTS["cob"].format(txid=txid), payload)
        resultado = self._resultado_cob(http, corpo, ms, url, txid)
        if resultado.sucesso and not resultado.pix_qrcode:
            resultado.sucesso = False
            resultado.status = "recusado"
            resultado.mensagem = "O banco não devolveu o código copia-e-cola."
        resultado.pix_expira_em = timezone.now() + timedelta(seconds=expira)
        self._registrar(pagamento, "autorizacao", resultado, payload)
        return resultado

    def consultar(self, pagamento):
        txid = pagamento.referencia_externa
        http, corpo, ms, url = self._chamar("GET", ENDPOINTS["cob"].format(txid=txid))
        # sem trilha aqui: a tela do Pix consulta a cada poucos segundos e
        # encheria a auditoria de linhas iguais
        return self._resultado_cob(http, corpo, ms, url, txid)

    def estornar(self, pagamento, valor: Decimal = None):
        """Devolução do Pix recebido. Precisa do EndToEndId do pagamento."""
        e2e = pagamento.pix_e2e_id
        if not e2e:
            consulta = self.consultar(pagamento)
            e2e = consulta.pix_e2e_id
            if e2e:
                pagamento.pix_e2e_id = e2e
                pagamento.save(update_fields=["pix_e2e_id"])
        if not e2e:
            raise ErroGateway("Pix sem identificação de pagamento no banco; não há o que devolver.")
        valor = Decimal(valor if valor is not None else pagamento.valor_estornavel)
        id_devolucao = ("D" + uuid.uuid4().hex)[:32]
        payload = {"valor": f"{valor:.2f}"}
        http, corpo, ms, url = self._chamar(
            "PUT", ENDPOINTS["devolucao"].format(e2e=e2e, id=id_devolucao), payload
        )
        status_bcb = str(corpo.get("status", "")) if isinstance(corpo, dict) else ""
        sucesso = http < 400 and status_bcb in DEVOLUCAO_OK
        resultado = ResultadoPagamento(
            sucesso=sucesso,
            status="estornado" if sucesso else pagamento.status,
            referencia_externa=str(corpo.get("rtrId") or id_devolucao) if isinstance(corpo, dict) else id_devolucao,
            mensagem="" if sucesso else (self._erros(corpo) or (corpo.get("motivo", "") if isinstance(corpo, dict) else "")),
            codigo_retorno=status_bcb or str(http),
            bruto=corpo,
            http_status=http,
            endpoint=url,
            duracao_ms=ms,
        )
        self._registrar(pagamento, "estorno", resultado, payload)
        return resultado

    # ----------------------------------------------------------- webhook
    def cadastrar_webhook(self, url_aviso: str) -> ResultadoPagamento:
        """Diz ao banco para onde avisar quando um Pix desta chave cair."""
        chave = self.provedor.santander_pix_chave.strip()
        payload = {"webhookUrl": url_aviso}
        http, corpo, ms, url = self._chamar(
            "PUT", ENDPOINTS["webhook"].format(chave=requests.utils.quote(chave, safe="")), payload
        )
        return ResultadoPagamento(
            sucesso=http < 400,
            status="",
            mensagem="" if http < 400 else self._erros(corpo),
            codigo_retorno=str(http),
            bruto=corpo,
            http_status=http,
            endpoint=url,
            duracao_ms=ms,
        )

    def testar_conexao(self) -> None:
        """Só pede o token: confirma certificado, Client ID e Client Secret."""
        self.provedor.access_token = ""
        self.provedor.access_token_expira_em = None
        self._token()

    def validar_webhook(self, corpo: bytes, assinatura: str) -> bool:
        """O código secreto do endereço é conferido na view.

        Aqui não há assinatura a conferir: o padrão do BCB não assina o
        corpo. A verdade vem da consulta em `interpretar_webhook`.
        """
        return True

    def interpretar_webhook(self, payload: dict) -> dict:
        """Um item de `{"pix": [...]}`; o status vem da consulta ao banco."""
        txid = str(payload.get("txid", ""))
        e2e = str(payload.get("endToEndId", ""))
        status = ""
        if txid:
            try:
                http, corpo, _ms, _url = self._chamar("GET", ENDPOINTS["cob"].format(txid=txid))
            except ErroGateway:
                corpo, http = {}, 0
            if http and http < 400 and isinstance(corpo, dict):
                status = MAPA_COB.get(str(corpo.get("status", "")), "")
        return {
            "tipo": "pix.recebido" if txid else "pix.sem_txid",
            "referencia_externa": txid,
            "status": status,
            "e2e_id": e2e,
        }
