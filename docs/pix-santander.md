# Pix pelo Santander

Com o Santander ligado, o Pix das compras cai direto na conta Santander da loja.
O cartão continua no adquirente padrão (Pagar.me). Desligado, nada muda.

## Como funciona no sistema

- **Driver:** `apps/payments/gateways/santander.py`. Segue a API Pix do Banco Central, que o Santander implementa.
- **Provedor à parte:** `ProvedorPagamento.santander()`.
  - O Santander nunca vira o provedor padrão, porque não passa cartão.
  - `cobrar_pix` usa `ProvedorPagamento.para_pix()`: vai pelo Santander quando ele está ligado e com o cadastro completo. Caso contrário, o Pix sai pelo padrão.
- **Autenticação:**
  - OAuth `client_credentials` (Client ID + Client Secret), mais o certificado digital da empresa (mTLS).
  - O certificado e a chave ficam no banco de dados em PEM, nunca no repositório.
  - A cada chamada eles vão para arquivos temporários, que são apagados em seguida.
  - O token fica em cache no provedor até 1 minuto antes de vencer.
- **Chamadas:**
  - `PUT /cob/{txid}`: cobrança imediata. O txid é gerado pela loja: 32 caracteres, começando por `AGRO`.
  - `GET /cob/{txid}`: consulta. É usada pela tela do Pix a cada poucos segundos e pelo aviso.
  - `PUT /pix/{e2eid}/devolucao/{id}`: devolução, usada pelo estorno do painel.
  - `PUT /webhook/{chave}`: cadastra o endereço de aviso. É feito pelo botão "Testar conexão".
- **Aviso de pagamento (webhook):**
  - Endereço: `https://agrocampo.online/pagamentos/webhook/santander/<código secreto>/`. O banco acrescenta `/pix` e a rota aceita as duas formas.
  - O aviso **não** é tomado como verdade. O sistema consulta a cobrança no banco antes de dar o pedido como pago.
- **QR Code:** o Santander devolve só o copia-e-cola. A tela do Pix desenha o QR no navegador (qrcodejs, cdnjs).

## Endereços (editáveis no painel)

| | Homologação | Produção |
|---|---|---|
| Token | `https://trust-pix-h.santander.com.br/oauth/token?grant_type=client_credentials` | `https://trust-pix.santander.com.br/oauth/token?grant_type=client_credentials` |
| API Pix | `https://trust-pix-h.santander.com.br/api/v1` | `https://trust-pix.santander.com.br/api/v1` |

Esses endereços vêm de integrações públicas (ACBr e outras), não da documentação oficial. A documentação oficial só abre para quem tem contrato e acesso ao portal. **Confirme com o Santander** e, se mudar, troque no painel, sem deploy.

## Onde configurar

Painel › Configurações › Pagamentos › **Pix pelo Santander**:

1. Preencha:
   - Client ID e Client Secret
   - chave Pix
   - certificado (texto PEM)
   - chave do certificado (texto PEM, sem senha)
2. Comece em **Homologação**, marque "Receber o Pix pelo Santander" e clique em **Testar conexão**. O teste pede um token e cadastra o aviso no banco.
3. Faça um Pix de teste. Depois troque para **Produção**, com as credenciais de produção, e teste de novo.

O Client Secret e a chave do certificado não voltam para a tela depois de salvos. Campo em branco mantém o valor que já está guardado.

### Certificado .pfx → PEM

O banco costuma pedir o certificado A1 da empresa (`.pfx`/`.p12`). Para colar no painel:

```
openssl pkcs12 -in certificado.pfx -clcerts -nokeys -out cert.pem
openssl pkcs12 -in certificado.pfx -nocerts -nodes -out chave.pem
```

Cole o conteúdo de `cert.pem` no campo do certificado e o de `chave.pem` no campo da chave. Se o banco mandar usar uma chave nova:

```
openssl req -new -newkey rsa:2048 -nodes -keyout chave.pem -out pedido.csr
```

Nesse caso, envie o `.csr` ou o `.crt` conforme a orientação do banco.

## O que pedir ao Santander

1. **Habilitar a API Pix (recebimento / cobrança imediata)** para a conta PJ da Agrocampo (CNPJ).
2. **Acesso ao Portal do Desenvolvedor** (developer.santander.com.br) para o usuário master da conta, com o token do ID Santander ativo. Depois, criar a aplicação do Pix.
3. **Client ID e Client Secret** da aplicação, de **homologação** e de **produção**.
4. **Certificado digital:**
   - Qual tipo aceitam: e-CNPJ A1 ICP-Brasil, certificado emitido pelo banco ou certificado próprio?
   - Como cadastrar a parte pública (`.crt`/`.cer`) na aplicação.
5. **Chave Pix** vinculada à conta. De preferência o CNPJ.
6. **Escopos liberados:** `cob.write`, `cob.read`, `pix.read`, `pix.write` (devolução), `webhook.write` e `webhook.read`.
7. **URLs exatas** de token e da API Pix, em homologação e produção. Confirmar se é `trust-pix(-h).santander.com.br`, com `/api/v1` ou `/api/v2`.
8. **Webhook:**
   - Podemos cadastrar pela API (`PUT /webhook/{chave}`)?
   - O banco chama o nosso endereço com certificado (mTLS)? Se sim, qual cadeia/CA devemos aceitar e de quais IPs ele chama?
9. **Homologação:** chave Pix de teste e como simular o pagamento de uma cobrança.
10. **Custos e limites:**
    - tarifa por Pix recebido
    - validade do token
    - limite de requisições por minuto
11. **Contato técnico** para dúvidas durante a homologação.
