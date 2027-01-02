# Relatório de implantação — servidor dedicado nuvem.center

**Host:** `65.108.46.17` · Debian trixie · 12 vCPU · 62 GB RAM · 436 GB (md2)
**Domínio implantado:** `agrocampo.online` (+ `www`)
**Data:** 21/08/2026
**Executado por:** Claude (Opus 5), a pedido de Kauã Santos Sacramento

Este documento existe para que outro analista consiga auditar exatamente o
que foi feito, reverter se quiser, e confirmar que **nada do que já rodava
foi alterado**.

---

## 1. Resumo em uma linha

O AgroCampo subiu como um **stack Docker próprio e isolado** em `/opt/agrocampo`,
publicado pelo Traefik já existente através de **um único arquivo novo** no
diretório dinâmico. Nenhum arquivo, container, volume ou rede pré-existente
foi modificado.

---

## 2. O que foi inspecionado antes de agir

Levantamento somente-leitura, antes de qualquer escrita:

| Verificação | Resultado |
|---|---|
| Virtualização disponível | Docker (sem libvirt/qemu/lxc instalados) |
| `/dev/kvm` | presente, mas sem ferramental de VM |
| Quem detém 80/443 | `nuvem-traefik` (Traefik v3.5) |
| Providers do Traefik | **apenas `file`** — provider docker removido de propósito |
| Diretório dinâmico | `/opt/nuvem-center/docker/traefik/dynamic`, `watch: true` |
| Resolver de certificado | `letsencrypt` (HTTP challenge no entrypoint `web`) |
| Stack existente | 18 containers `nuvem-*` (Nextcloud multi-tenant, painel, site, OnlyOffice, netdata, uptime-kuma) |
| DNS `agrocampo.online` | já apontando para `65.108.46.17` |

---

## 3. Decisão de arquitetura — e por que não é uma VM

O pedido original era "uma máquina virtual, como uma VPS dentro do dedicado".
**Não foi entregue uma VM de verdade.** Motivo:

- o host não tem `libvirt`, `qemu` nem `virt-install`;
- instalar uma stack de virtualização completa num servidor que já serve
  três tenants Nextcloud em produção seria uma mudança grande, exigiria
  pacotes novos e possivelmente reboot — exatamente o tipo de risco que a
  instrução "não mexer no que existe" pede para evitar.

O que foi entregue no lugar: um **stack Docker isolado**, com

- rede interna própria (`agrocampo_interna`) — os containers do AgroCampo
  não enxergam os containers do Nuvem Center e vice-versa;
- volumes próprios (`agrocampo_dados_db`, `agrocampo_media`, `agrocampo_estaticos`);
- **teto de CPU e memória por container** (a parte de "recursos básicos");
- banco próprio (PostgreSQL 16), sem porta publicada no host.

Isso dá isolamento de rede, de dados e de recursos. **Não dá isolamento de
kernel** — é a diferença real para uma VM. Se o requisito for isolamento de
kernel, é preciso instalar KVM/libvirt e refazer, e isso é uma decisão sua.

---

## 4. O que foi CRIADO (tudo novo, nada sobrescrito)

### 4.1 Diretório da aplicação

```
/opt/agrocampo/                 clone de github.com/kauasantossacramento/agrocampo
├── .env                        segredos, modo 600, dono root
├── CREDENCIAIS.txt             resumo de acesso, modo 600
├── docker-compose.yml
└── deploy/nginx.conf
```

Nada foi escrito em `/opt/nuvem-center/**` exceto o item 4.3.

### 4.2 Containers, volumes e rede

| Container | Imagem | Limite | Função |
|---|---|---|---|
| `agrocampo-nginx` | `nginx:1.27-alpine` | 0.5 CPU / 256 MB | borda: `/static/`, `/media/`, proxy |
| `agrocampo-web` | `agrocampo/web:latest` (build local) | 2 CPU / 2 GB | Django + Gunicorn (3 workers) |
| `agrocampo-db` | `postgres:16-alpine` | 1 CPU / 1 GB | banco |
| `agrocampo-cron` | `agrocampo/web:latest` | 0.5 CPU / 512 MB | assinaturas, 06:00 |

Rede criada: `agrocampo_interna` (bridge).
Rede **usada como externa, sem alteração**: `nuvem_net` — só o `agrocampo-nginx`
se conecta a ela, e apenas para o Traefik conseguir alcançá-lo.

Volumes criados: `agrocampo_dados_db`, `agrocampo_media`, `agrocampo_estaticos`.

**Nenhuma porta do host foi publicada.** O stack é alcançável só pela rede
interna do Docker e pelo Traefik.

### 4.3 O único arquivo escrito fora de `/opt/agrocampo`

```
/opt/nuvem-center/docker/traefik/dynamic/agrocampo.yml   (novo, root:root 644)
```

Conteúdo: um router `agrocampo` e um service apontando para
`http://agrocampo-nginx:80`, com `certResolver: letsencrypt` e o middleware
`compressao@file`.

Por que aqui: o Traefik deste host tem **apenas o provider `file`** — labels
no container não são lidas, então não havia outro caminho.

Por que é seguro:

- é um **arquivo novo**; nenhum `.yml` existente foi tocado;
- `providers.file.watch: true` carregou a rota **sem reiniciar o Traefik**;
- md5 de todos os arquivos pré-existentes foi conferido antes e depois — **idênticos**:

```
cde8b27ae5bb7f21f2ff6f5aff893add  middlewares.yml
a6d89e96d4ea0ebefa105e1ed87b7b32  servicos.yml
2abadfdc8cba05c182b8bd79f1dd5a3b  tenant-conmac.yml
423552eda370d747090cb3e9dd9ab088  tenant-empresa-de-teste-2.yml
e11975dca8389ba23a411281f16bb8c0  tenant-empresa-de-teste-3.yml
```

O nome `agrocampo.yml` foge do padrão `tenant-*.yml` de propósito: deixa
óbvio que não é um tenant do Nuvem Center e que os scripts de tenant
(`provision-tenant.sh`, `suspend-tenant.sh`) não devem tocá-lo.

### 4.4 Certificado TLS

Emitido pelo resolver `letsencrypt` que já existia, gravado no volume
`docker_traefik_acme` que o Traefik já usava. Cobre `agrocampo.online` e
`www.agrocampo.online`, válido até 19/11/2026, renovação automática pelo
mesmo mecanismo dos demais domínios.

---

## 5. O que NÃO foi tocado

- `/opt/nuvem-center/docker/docker-compose*.yml`
- `traefik.yml` (configuração estática)
- `middlewares.yml`, `servicos.yml`, `tenant-*.yml`
- qualquer container, volume ou rede `nuvem-*` / `nuvem_*`
- `sshd`, `fail2ban`, `ufw`, `mdadm`
- pacotes do sistema — **nenhum `apt install` foi executado**
- crontab do host (o cron do AgroCampo vive dentro de um container)

---

## 6. Verificação pós-implantação

Serviços pré-existentes, checados **depois** da publicação:

| Alvo | HTTP | Observação |
|---|---|---|
| `https://nuvem.center/` | 200 | |
| `https://www.nuvem.center/` | 200 | |
| `https://conmac.nuvem.center/` | 302 | redirect de login do Nextcloud (normal) |
| `https://agrocampo.online/` | 200 | |

Uptime dos containers pré-existentes conferido após a mudança: **2 a 4 dias**,
ou seja, os valores originais. O próprio `nuvem-traefik` permaneceu com
"Up 3 days" — confirmando que não houve restart.

Consumo do stack novo em repouso:

```
agrocampo-nginx   0.17%   10 MiB / 256 MiB
agrocampo-web     4.48%  189 MiB / 2 GiB
agrocampo-db      3.58%   31 MiB / 1 GiB
agrocampo-cron    0.00%  0.7 MiB / 512 MiB
```

RAM do host após a implantação: 3.8 GB de 62 GB.

---

## 7. Operação

```bash
# status / logs
docker compose -f /opt/agrocampo/docker-compose.yml ps
docker compose -f /opt/agrocampo/docker-compose.yml logs -f web

# atualizar a aplicação
cd /opt/agrocampo && git pull && docker compose up -d --build

# reiniciar só a aplicação (não toca no banco)
docker compose -f /opt/agrocampo/docker-compose.yml restart web
```

Credenciais em `/opt/agrocampo/CREDENCIAIS.txt` (modo 600).

---

## 8. Como reverter por completo

```bash
# 1. tira a rota (o Traefik reage sozinho, sem restart)
rm /opt/nuvem-center/docker/traefik/dynamic/agrocampo.yml

# 2. derruba o stack e os volumes
cd /opt/agrocampo && docker compose down -v

# 3. remove a aplicação e a imagem
rm -rf /opt/agrocampo
docker rmi agrocampo/web:latest
```

Depois disso o host volta exatamente ao estado anterior. Nenhum pacote,
serviço do sistema ou arquivo do Nuvem Center precisa ser desfeito, porque
nenhum foi alterado.

---

## 9. Pontos de atenção para o analista

1. **Não é VM.** Isolamento de rede/dados/recursos, sim; de kernel, não.
   Ver seção 3.
2. **Um arquivo fora do diretório da aplicação.** O `agrocampo.yml` no
   dynamic do Traefik. Se algum script de deploy do Nuvem Center regenerar
   aquele diretório inteiro, essa rota some e `agrocampo.online` sai do ar —
   vale checar se `render-config.sh` limpa a pasta.
3. **Sem porta publicada.** O Postgres do AgroCampo não é acessível do host
   nem da rede; só de dentro de `agrocampo_interna`.
4. **`docker compose up -d` recria o container do banco quando o compose
   muda.** Durante essa janela a aplicação responde 500 (`failed to resolve
   host 'db'`). Já mitigado com `CONN_HEALTH_CHECKS`, mas para atualizações
   prefira `docker compose up -d --no-deps web`.
5. **Modo simulado de pagamento.** Enquanto as credenciais da Stone não
   forem cadastradas em `/painel/configuracoes/`, nenhuma transação real
   acontece — a loja aceita pedidos, mas não movimenta dinheiro.

---

## 10. Atualização de 22/08/2026 — entrega, tamanhos e linhas

Segunda intervenção no servidor. Mesmo princípio da primeira: **nada fora de
`/opt/agrocampo` foi tocado**.

### O que foi executado, na ordem

```bash
# 1. backup do banco antes de qualquer migração
docker exec agrocampo-db pg_dump -U agrocampo agrocampo \
  | gzip > /root/backup-agrocampo-20260822-1142.sql.gz     # 26 KB

# 2. código novo
cd /opt/agrocampo && git pull --ff-only origin main        # 5226d32 -> a03d719

# 3. imagem da aplicação (só o serviço web)
docker compose build web

# 4. migrações, em container descartável e sem subir dependências
docker compose run --rm --no-deps web python manage.py migrate

# 5. troca só do container da aplicação
docker compose up -d --no-deps web
```

### Migrações aplicadas

| App | Migração |
|---|---|
| shipping | `0001_initial` (app novo: Cidade, Localidade, RegraEntrega) |
| accounts | `0002_endereco_cidade_atendida_endereco_localidade_and_more` |
| catalog | `0007_produto_linha_alter_produto_unidade_variacaoproduto` |
| cart | `0003_alter_itemcarrinho_unique_together_and_more` |
| core | `0006_siteconfig_aviso_entrega_and_more` |
| core | `0007_banner_produtos_alter_banner_posicao` |
| core | `0008_siteconfig_logo_altura` |
| orders | `0004_itempedido_variacao_itempedido_variacao_rotulo_and_more` |

Todas aditivas: campos e tabelas novas. Nenhuma coluna removida ou renomeada,
nenhum dado existente reescrito pelas migrações.

### Dados alterados à mão (só dois comandos)

1. **`SiteConfig.horario_atendimento` esvaziado.** O valor `"Seg a sex, 8h às
   18h · Sáb, 8h às 12h"` era invenção minha da primeira rodada, remanescente
   da limpeza anterior. A loja informa o horário real pelo painel.
2. **Ordem das espécies.** Cão e Gato estavam nas posições 20 e 21 e o corte
   da vitrine era 14, então nunca apareciam na home. Reordenados conforme a
   lista do `seed.py`. O comando só fez `UPDATE ordem, destaque_home` em
   registros já existentes — não criou, não apagou, não renomeou nada.

### Verificação depois do deploy

| Item | Antes | Depois |
|---|---|---|
| `md5sum` dos 7 arquivos em `traefik/dynamic/` | — | **idênticos** |
| Containers `nuvem-*` | 15 no ar | 15 no ar, **sem reinício** |
| `https://nuvem.center/` | — | 200 |
| `https://conmac.nuvem.center/` | — | 302 (comportamento normal) |
| `agrocampo-db`, `-nginx`, `-cron` | up 35h | **up 35h** (não recriados) |
| `agrocampo-web` | up 23h | recriado, `healthy` |

Rotas conferidas em produção: `/`, `/catalogo/`, `/catalogo/?linha=ouro`,
`/carrinho/`, `/conta/cadastrar/`, `/entrega/onde-entregamos/` → todas 200;
`/painel/` → 302 para o login, como esperado.

### Estado dos dados após a atualização

Nada foi pré-preenchido. O lojista configura tudo pelo painel:

- Cidades atendidas: **0** — até cadastrar a primeira, o frete continua sendo
  o valor global de `SiteConfig.frete_valor`.
- Localidades e avisos de entrega: **0**.
- `entrega_a_partir_de`: **vazio**.
- Produtos com linha (Ouro/Prata/Bronze): **0** — as três vitrines da home só
  aparecem quando houver produto em cada linha.
- Variações (tamanhos): **0**.
- Telefone, WhatsApp, endereço, e-mail e horário: **todos vazios**.

> O `seed.py` cria a cidade de Valença/BA **desativada e com frete 0,00**, de
> propósito: uma cidade ativa com frete zero anunciaria entrega grátis, um
> preço que ninguém combinou. Em produção o seed não roda de novo (o
> entrypoint detecta catálogo populado), então nem essa cidade existe lá.

### Rollback desta atualização

```bash
cd /opt/agrocampo
git checkout 5226d32
docker compose build web && docker compose up -d --no-deps web
gunzip -c /root/backup-agrocampo-20260822-1142.sql.gz \
  | docker exec -i agrocampo-db psql -U agrocampo agrocampo
```

As migrações são aditivas, então voltar só o código já funciona; restaurar o
dump só é necessário se houver dados novos a descartar.

### 10.1 Segunda entrega do mesmo dia (22/08, à tarde)

Mesmo procedimento: backup, `git pull`, `build web`, `migrate` em container
descartável, `up -d --no-deps web`.

- Migração aplicada: `core.0009_banner_video_alter_banner_posicao`
  (campo `video` no banner e nova posição "Apresentação").
- Backup: `/root/backup-agrocampo-20260822-*.sql.gz`.
- Dado alterado à mão: as quatro fichas de produto receberam uma linha
  (Ouro/Prata/Bronze) **como exemplo**, distribuídas por preço, para as três
  vitrines da home não aparecerem vazias. É classificação comercial — o
  lojista troca no cadastro do produto quando quiser.
- Conferência: md5 do conjunto de arquivos do Traefik inalterado, 15
  containers `nuvem-*` sem reinício, `nuvem.center` respondendo 200.

### 10.2 Terceira entrega (23/08) — limite de upload

Mesmo procedimento de sempre. Uma diferença: além do `web`, o **nginx do
AgroCampo** precisou ser recriado.

Motivo: `deploy/nginx.conf` entra no container como bind mount de arquivo
único. O `git pull` grava um arquivo novo (inode novo) e o container continua
enxergando o antigo — `nginx -s reload` relê o mesmo conteúdo de sempre.
Só `docker compose up -d --no-deps --force-recreate nginx` resolve.

```bash
docker compose up -d --no-deps web
docker compose up -d --no-deps --force-recreate nginx
```

`--no-deps` garante que `db` e `cron` não são tocados — os dois seguem com
2 dias de uptime.

O que mudou na borda: `client_max_body_size` de 25M para 80M e timeouts de
300 s, porque o vídeo de banner de 30,6 MB do lojista batia em 413. Conferido
depois do deploy com um POST de 35 MB: a resposta é 403 (CSRF do Django), ou
seja, o nginx leu o corpo inteiro e entregou à aplicação.

#### Sobre a verificação por md5 do Traefik

Nas entregas anteriores eu comparava o md5 do conjunto de arquivos em
`traefik/dynamic/`. **Esse sinal deixou de valer**: o próprio Nuvem Center
provisiona tenants e reescreve esses arquivos sozinho. Entre 22 e 23/08
apareceram `tenant-lab-kaua.yml` e `tenant-matematica1.yml`, e
`middlewares.yml`, `servicos.yml` e três `tenant-*.yml` mudaram — nada disso
partiu daqui.

A verificação correta é o md5 do **`agrocampo.yml`**, que é o único arquivo
meu naquele diretório:

```
79ae25137eede851e1a4ce31fa2c3c23  agrocampo.yml
```

Esse valor está igual desde a primeira instalação, em 21/08.

### 10.3 Quarta entrega (21/09/2026) — itinerário, WhatsApp automático, Silvinha e home vitrine

Mesmo procedimento; **um container novo** neste stack (`agrocampo-whatsapp`).
Nada fora de `/opt/agrocampo` foi tocado.

```bash
docker exec agrocampo-db pg_dump -U agrocampo agrocampo | gzip > /root/backup-agrocampo-20260921-0652.sql.gz   # 39 KB
cd /opt/agrocampo && git pull --ff-only origin main        # 8ab8a68 -> ce5eb0e
# .env: acrescentadas WHATSAPP_WEB_TOKEN (openssl rand -hex 32) e SITE_URL
docker compose build web && docker compose build whatsapp
docker compose run --rm --no-deps web python manage.py migrate
docker compose up -d --no-deps web
docker compose up -d --no-deps whatsapp
```

Migrações aplicadas (todas aditivas):

| App | Migração |
|---|---|
| assistant | `0001_initial` (tabela `ConversaAssistente`) |
| core | `0011_siteconfig_assistente_ativo_and_more` (campos do WhatsApp automático e da Silvinha) |
| core | `0012_layout_home_e_logo_maior` (campo `layout_home`; `logo_altura` 46 → 64 só em quem estava no padrão) |
| notifications | `0003_mensagemwhatsapp` (tabela de log) |

Container novo:

| Container | Imagem | Limite | Função |
|---|---|---|---|
| `agrocampo-whatsapp` | `agrocampo/whatsapp:latest` (build local, Node 20 + Chromium) | 1 CPU / 1 GB, `shm_size` 256 MB | sessão do WhatsApp Web; só na rede `agrocampo_interna`, sem porta publicada |

Volume novo: `agrocampo_whatsapp_sessao` (pareamento persistido).

> **Risco assumido pelo lojista:** o envio automático usa o WhatsApp Web por
> robô (whatsapp-web.js), não a API oficial. Viola os Termos do WhatsApp e o
> número pareado pode ser banido. Interruptor em Painel › Configurações ›
> WhatsApp; desligado, o `wa.me` manual continua. Ver `deploy/whatsapp/README.md`.

Verificação depois do deploy:

| Item | Resultado |
|---|---|
| `/`, `/catalogo/`, `/entrega/onde-entregamos/` | 200 · home já no estilo **vitrine** (`class="tema-vitrine"`) |
| `/painel/`, `/painel/itinerario/` | 302 para o login (esperado) |
| `/assistente/conversar/` (GET) | 405 — só aceita POST (esperado) |
| `agrocampo-whatsapp` | up; log `QR gerado — aguardando leitura`; o Django enxerga o serviço (`estado: aguardando_qr`) |
| `agrocampo-web` | recriado, `healthy` |
| `agrocampo-db`, `-nginx`, `-cron` | **não recriados** (4 semanas de uptime) |
| md5 `agrocampo.yml` | `79ae25137eede851e1a4ce31fa2c3c23` — inalterado |
| Containers `nuvem-*` | 32 no ar, sem reinício; `nuvem.center` → 200 |
| Consumo | whatsapp 277 MB, web 184 MB, db 35 MB, nginx 11 MB |

Estado dos dados: nada pré-preenchido. Ficam com o lojista:

- Chave do Gemini e interruptor da Silvinha (Painel › Configurações › Silvinha).
- Leitura do QR com o chip **dedicado** e interruptor do WhatsApp automático.
- Logo nova (Aparência) e cartazes 16:5 para o carrossel (Conteúdo › Banners).

Reversão desta entrega:

```bash
# só o layout: Painel › Configurações › Aparência › Estilo da home → Clássico (sem deploy)
# código inteiro:
cd /opt/agrocampo && git checkout 8ab8a68
docker compose build web && docker compose up -d --no-deps web
docker compose stop whatsapp && docker compose rm -f whatsapp
gunzip -c /root/backup-agrocampo-20260921-0652.sql.gz | docker exec -i agrocampo-db psql -U agrocampo agrocampo  # só se quiser descartar dados novos
```

### 10.4 Quinta entrega (21/09/2026, manhã) — capa, seções, promoções, compra

Só o `web` foi recriado. Backup: `/root/backup-agrocampo-20260921-0746.sql.gz`.
Código `9189dae → e29310a`. Migrações (aditivas): `catalog.0008`, `core.0013`,
`core.0014`. Dados alterados pelas migrações, de propósito: `desconto_assinatura_padrao`
10 → **0** (decisão do lojista) e o interruptor da apresentação (vídeo) **desligado**
por padrão — o carrossel de slides abre a home sozinho. Verificado: `/` 200 com 11
seções, `/entrega/calcular/` 200, manifest com os ícones novos, `agrocampo.yml`
inalterado, `nuvem.center` 200, `db/nginx/cron/whatsapp` não recriados.

Dados de conteúdo alterados à mão logo depois (a pedido do lojista, para
bater com o fim do desconto de assinatura e da etapa de aprovação):
garantia 3 → "Assinatura sem compromisso / Receba de novo sem precisar
pedir"; banner 2 → "Assine e nunca deixe faltar."; banner de apresentação
sem o título "."; página Entregas e prazos → "Pedidos pagos até as 14h".

### 10.5 Sexta entrega (21/09/2026, tarde) — busca, carrossel único, prazo

Só o `web` recriado; backup automático antes (`/root/backup-agrocampo-20260921-*.sql.gz`).
Código `6fc3104 → 9162e9b`. Migrações aditivas: `core.0015`, `core.0016`
(hora de corte, padrão 14h), `shipping.0002` (rótulos). O vídeo de apresentação
já cadastrado passou a ser o primeiro slide do carrossel. Verificado: `/`,
`/busca/sugestoes/`, `/carrinho/`, `/catalogo/` → 200; `agrocampo.yml` e
`nuvem.center` inalterados.

### 10.6 Ajustes de 21/09 (manhã, após a sexta entrega)

- `1b514c1`: pontos e setas do carrossel sobre a mídia no celular (sem faixa
  vermelha abaixo do vídeo). Só o `web` recriado.
- Dados, a pedido do lojista: os dois banners de texto do carrossel foram
  **despublicados** (fica só o vídeo por enquanto; religar em Conteúdo › Banners);
  **Valença/BA** cadastrada como cidade sede, **frete grátis**, viagem **às sextas**,
  antecedência 0. Conferido: `/entrega/calcular/` → grátis, próxima sexta.

### 10.7 Sétima entrega (21/09/2026) — compra pelo chat e Gemini ligado

`215a35f → 2acd53d`, só o `web` recriado, sem migração. Dados: chave do Gemini
cadastrada no painel (SiteConfig, não no `.env`), modelo `gemini-3.6-flash`
(o 2.5 responde 404 para contas novas), assistente **ligada**. Verificado em
produção: conversa com intenção de compra devolve a ação com o produto e a
quantidade certos; `acao/comprar` sem login pede acesso.

### 10.8 Banners com tamanho opcional, tempo e destino (10/10/2026)

Código `fc75759 → 593e1be`. Em Conteúdo › Banners da home, o lojista escolhe
padronização **Sim/Não** e moldura **1600 × 500**, **1600 × 900** ou **1600 ×
800 px**. A moldura preserva a arte inteira; sem padronização, cada mídia
mantém a proporção original. Aplica-se às imagens e vídeos do carrossel e da
apresentação. Cada banner tem tempo próprio, entre **1 e 300 segundos**,
e destino para link, catálogo completo, categoria ou produtos selecionados.
Um produto abre sua página; vários abrem uma seleção no catálogo. Os destinos
automáticos anteriores continuam funcionando. Produtos fora do ar ou na
lixeira não entram na seleção. A escolha por caixas facilita o uso no celular.

Migração aditiva e reversível: `core.0020_configuracao_banners_home`. Os banners
existentes recebem **6,5 segundos**, destino automático e moldura padronizada
16:5. A ida/volta da migração foi verificada numa cópia descartável do banco,
preservando banners, links e referências às mídias. Suíte completa: **308
testes passaram**, além da verificação dos temporizadores e pausas do
carrossel/apresentação com Node.

Backup final validado com `gzip -t`:
`/opt/agrocampo/backups/pre-publicacao-banners-20261010-100230.sql.gz`.
Os backups ficam dentro do diretório autorizado e foram excluídos do Git e
do contexto de build. A migração rodou com `docker compose run --rm --no-deps
--entrypoint python web manage.py migrate --noinput`; a subida usou
`docker compose up -d --no-deps --wait --wait-timeout 60 web`.

Só `agrocampo-web` foi recriado e ficou saudável. A comparação dos inventários
antes/depois confirmou os **outros 54 containers com os mesmos IDs, horários
de início e contadores de reinício**, incluindo banco, nginx, cron e WhatsApp
do AgroCampo. Nenhum arquivo fora de `/opt/agrocampo` foi alterado. Inventários
e script de verificação ficaram em `/opt/agrocampo/backups/`.

Verificação em produção: home, catálogo, carrinho, configurações e modal dos
banners responderam corretamente. O conteúdo da loja não foi editado durante
essas verificações. A conferência visual por navegador ficou indisponível:
a sessão não tinha navegador conectado; HTML, formulários e comportamento
dos temporizadores foram verificados por testes e requisições.

Reversão apenas do código, preservando o banco e os uploads: voltar ao commit
`fc75759`, reconstruir `web` e subir com `--no-deps`. Os campos novos podem
permanecer no banco, pois a versão anterior os ignora.

### 10.9 Faixa promocional entre as seções (26/10/2026)

Commit `1612fdd`. A posição *Faixa promocional*, que existia no cadastro de
banners desde o início mas não era desenhada em lugar nenhum, virou seção da
home — entre o "Por que comprar" e o "Cadastre seu e-mail", na largura das
outras seções. Migração `core.0028` encaixa a chave `faixa_banner` na ordem
já salva, logo depois de `porque`, e é reversível.

O quadro sai na proporção da própria arte (medida lida do arquivo pela view),
porque o cartaz do fornecedor traz texto dentro da imagem e a moldura fixa de
16:5 cortaria a chamada. As duas faixas — esta e a do fim da página — passaram
a dividir a mesma partial (`core/secoes/_faixa_de_banners.html`).

Procedimento: `pg_dump` (`backups/pre-faixa-2026-10-26-1532.sql.gz`) →
`git pull --ff-only` → `docker compose build web` → `migrate` →
`up -d --no-deps web`. O cartaz da Indubras foi publicado nessa posição
(banner 8, 4160 × 2339). Conferido em produção no computador e no celular.

Pendente do lojista: a marca Indubras ainda não existe no catálogo, então o
clique no cartaz leva ao catálogo completo. Cadastrada a marca, basta trocar
o destino do banner para ela.

**Ajuste do mesmo dia (26/10/2026, tarde).** Commit `ae9e3d5`. O cartaz passou
a sair em faixa 16:5 de verdade: a arte inteira no meio e o cenário seguindo
nas laterais, desfocado e com a borda esfumada — recorte coerente, sem cortar
logo, chamada ou frasco. Entregue em WebP no tamanho de exibição: 1 MB virou
166 KB no computador e 85 KB no celular, onde a faixa larga viraria uma tira
ilegível e por isso a arte do celular manda na altura do quadro. O JPEG
original de 1 MB foi removido de `media/banners/`.

### 10.10 Pagar.me como adquirente (04/11/2026)

Commit `cb3605f`. O driver que se chamava "Stone / Pagar.me" falava só a API
da Stone (OAuth em `api.stone.com.br`). A Pagar.me é outra API — Basic em
`api.pagar.me/core/v5` — e é a que a Stone entrega a quem contrata pagamento
online. Agora são dois drivers separados, com um `pagarme.py` próprio
cobrindo cartão, Pix, boleto, captura, consulta, cancelamento, estorno
parcial e cartão salvo.

Procedimento: `pg_dump` (`backups/pre-pagarme-2026-11-04-*.sql.gz`) →
`git pull --ff-only` → `docker compose build web` → `up -d --no-deps web`.
Migração `payments.0003` aplicada pelo entrypoint.

**Credenciais.** Gravadas direto no banco de produção, nos campos de
**produção** do provedor — nunca no repositório, que é público. São chaves
reais: o recebedor ativo na conta é VETERINARIA AGRO-CAMPO, CNPJ
42.073.031/0001-12, conferido por uma chamada somente de leitura
(`GET /charges?size=1`, HTTP 200).

**A loja segue em modo simulado de propósito.** Driver `simulado`, ambiente
`sandbox`: ligar a Pagar.me em produção faz toda compra passar de verdade no
cartão do cliente, e essa virada é decisão do lojista, não do deploy. Para
ligar: *Configurações › Pagamentos* → Driver **Pagar.me**, Ambiente
**Produção**, salvar.

Pendente do lojista: cadastrar o webhook `/pagamentos/webhook/pagarme/` no
painel da Pagar.me (eventos `charge.paid`, `charge.payment_failed`,
`charge.refunded`) e, se quiser, o usuário/senha Basic do webhook.

**Virada para produção (04/11/2026, mesmo dia).** A pedido do lojista, com
o webhook já cadastrado no painel da Pagar.me: provedor renomeado para
"Pagar.me", driver `pagarme`, ambiente `producao`. Backup antes
(`backups/pre-pagarme-producao-*.sql.gz`). Conferido no servidor:
credenciais completas, driver ativo `pagarme`, API respondendo do container
(350–500 ms; a primeira conexão levou 7,4 s). Métodos no checkout: cartão e
Pix; boleto segue desligado. Nenhum webhook recebido até a virada — o
primeiro chega com a primeira venda.

Reversão sem deploy: *Configurações › Pagamentos* → Driver **Simulado**.

## 15/12/2026 — Cielo em produção (commit ee2b54a)

- Backup: `backups/antes-cielo-20261215-1757.sql.gz`. Migrações: `catalog.0025`, `payments.0005`.
- Novo `ProvedorPagamento` "Cielo" (produção, padrão), com as chaves do lojista gravadas só no banco. O cadastro antigo ("Pagar.me", pk 1) estava em **driver simulado** e ficou como não-padrão.
- Teste: consulta OK. Pix de R$ 1,00 gerado (status 12, Pix habilitado). Pix não pago não aceita cancelamento (309) e apenas expira.
- Pendente: URL de notificação na Cielo (`/pagamentos/webhook/cielo/`) e primeira compra real com cartão.

## 17/12/2026 — Compra rápida, login por CPF, SEO e limpeza dos testes

- Backups: `backups/antes-limpar-testes-20261217.sql.gz` e `backups/antes-compra-rapida-seo-20261217.sql.gz`.
- Limpeza no banco: apagados os 5 pedidos de teste (PED-26767235, PED-26860094, PED-26653295, PED-26795718 e o Pix real de R$ 1,00 PED-26436314, que não foi estornado), com pagamentos, transações, estorno, itens, eventos e 15 notificações; 28 conversas de teste da Silvinha; 9 carrinhos dos testes; 1 movimento de estoque. As contas de usuário, o cupom INAUGURA10 e os produtos foram mantidos.
- Estoque: os 280 produtos já estavam com "sem controle de estoque". Os filtros que ainda olhavam a quantidade foram corrigidos.
- Deploy 9775d3d: migração accounts.0005_compra_rapida. Verificado: /robots.txt, /sitemap.xml (345 URLs), canônico, JSON-LD Product/Offer/BreadcrumbList e PetStore/WebSite, e a escolha Criar cadastro / Compra rápida.

## 17/12/2026 — Razão social e CNPJ no rodapé (commit 9aa10c0)

- Backup: `backups/antes-razao-social-20261217.sql.gz`. Migração core.0036_razao_social.
- Rodapé: "SILVIA APARECIDA DUARTE DA SILVA · CNPJ 42.073.031/0001-12"; JSON-LD com legalName e taxID. Editável no painel, em Configurações.

## 18/12/2026 — Botão "+" do carrinho, Pix recusado e imagens leves (commit 6e31b66)

- Backup: `backups/antes-botao-mais-20261218.sql.gz`. Sem migração.
- Banners 5, 6 e 8 ganharam a versão WebP (02_BR 3,4 MB → 345 KB; ART_PAISAGEM 4,1 MB → 442 KB). Os originais continuam no lugar.
- Logos do topo e do rodapé passam a sair de `media/site/leve/*-480.webp`, gerados na primeira visita (571 KB → 45 KB).
- Verificado no ar: o "+" do carrinho vai de 1 para 2 e depois para 3; o topo usa o logo leve; a home usa os banners WebP.
- Cielo: o servidor continua recebendo 403 "Access Denied" (Akamai) em api e apiquery. Pagamentos 22 a 27, de 4 pedidos, foram recusados hoje.

## 20/12/2026 — Cielo por saída brasileira (commit 6e00085)

- Backup: `backups/antes-relay-cielo-20261220.sql.gz`. Sem migração. Recriados web e cron.
- `.env` ganhou `CIELO_PROXY_URL` (com senha, não exibir). A mesma URL está em `/root/.config/kstec/cielo-proxy.url` (600), fora de /opt/agrocampo, como pede o roteiro do relay.
- Só as chamadas da Cielo passam pelo relay. Para voltar à conexão direta: esvaziar a variável e recriar web e cron.
- Cartão: resposta perdida agora é conferida na Cielo antes de liberar nova tentativa.
- Verificado pelo site: consulta 200 e Pix de R$ 1,00 gerado (pedido TESTE-RELAY-20261220 na Cielo, não pago). Cartão ainda sem compra real.

## 21/12/2026 — CSRF no login, Pix conferido pelo cron e www (commit 5c2c991)

- Backup: `backups/antes-csrf-pix-20261221.sql.gz`. Sem migração. Recriados web, cron e nginx.
- O 403 de CSRF às 09:42 veio de dois toques em "Entrar" (o 1º logou e trocou o código). Agora: tela de aviso no lugar do 403, envio único dos formulários e telas de login sem cache.
- O cron roda `conferir_pix` a cada 5 minutos (Pix pendentes das últimas 48 h).
- `www.agrocampo.online` passa a redirecionar (301) para `agrocampo.online`.
- **Atenção:** o `deploy/nginx.conf` é montado como arquivo. Depois de um `git pull` que o altere, é preciso `docker compose up -d --no-deps --force-recreate nginx`; o `nginx -s reload` continua lendo a versão antiga.
- Primeira venda real com cartão: PED-26979819, R$ 77,90, capturada às 07:11 pelo relay.

## 22/12/2026 — Cupom por produto (commit 2c16738)

- Backup: `backups/antes-cupom-produto-20261222.sql.gz`. Migração `orders.0008_cupom_por_produto` (lista de produtos no cupom; vazia = carrinho inteiro). Recriados web e cron.
- Painel › Cupons: campo "Vale só para estes produtos" e coluna "Vale para". Editar produto › Preço: botão "+ Criar cupom" (% só para aquele produto).
- Criado a pedido do lojista: `SIMPARIC10`, 10%, sem validade, só para "Lepecid Br Spray 400ml - Ouro Fino" (pk 282). Conferido com carrinho de teste desfeito: 2 Lepecid + 1 Simparic → R$ 3,00 de desconto, só no Lepecid.

## 23/12/2026 — Anos de mercado e Silvinha sem IA (commit 03b641c)

- A pedido do lojista: `SiteConfig.ano_fundacao` 2012 → 1992; a home mostra "34 anos de mercado". Só dado, sem deploy.
- Desde 11:12 o Gemini recusa toda pergunta: 429 "exceeded its monthly spending cap" (limite de gasto do projeto no AI Studio). A loja usou só 15 perguntas em 30 dias; o limite é da conta dona da chave e precisa ser aumentado lá.
- Enquanto isso, a Silvinha responde as perguntas de produto pela busca do site (cartões + botão de atendente). Backup: `backups/antes-silvinha-busca-20261223.sql.gz`. Sem migração. Recriados web e cron. Conferido em produção com transação desfeita.

## 29/12/2026 — Frete de Guaibim e parcelas por valor (commits e1af3c1, 792c869, d13ec5b)

- Caso: PED-26652634 (Guaibim) pagou R$ 24,90 de frete (valor genérico) no lugar de R$ 10. O cliente deixou "Não está na lista" e escreveu Guaibim na rua. **Estorno parcial de R$ 14,90 feito pela Cielo** (pagamento 39, a pedido do lojista), com evento no pedido.
- Correção: o endereço reconhece a cidade atendida pelo texto (lugar específico vence a sede; CEP de fora, no campo ou escrito na rua, não reconhece). Sem reconhecer, o formulário exige escolher a cidade ou marcar "Minha cidade não está na lista". Os 5 endereços sem cidade foram revistos: 4 ligados (2 Guaibim, 2 Valença), 1 de Boa Vista do Tupim ficou sem cidade, como deve.
- Pedidos antigos com R$ 24,90 e ainda não pagos: PED-26550228 e PED-26842283 (Boa Vista do Tupim, correto) e PED-26312004 (São Félix, Valença; deveria ser grátis).
- Parcelas (Cielo): `faixas_parcelas = "50=2, 250=3"`, máximo 3, todas sem juros. Abaixo de R$ 50, só à vista. Editável em Painel › Configurações. O servidor limita as parcelas pela faixa.
- Backups: `antes-frete-guaibim-20261229`, `antes-parcelas-20261229`. Migração `payments.0006_faixas_parcelas`.

## 29/12/2026 (tarde) — Frete a combinar, não finalizadas, "Separado", som (444ab41, 64ad381)

- Cidade fora da lista: frete a combinar (não mais R$ 24,90 genérico). Carrinho e pedido iguais.
- Valença: aviso "Entrega grátis em Valença, no mesmo dia." (antes falava em sextas).
- PED-26312004: frete de R$ 24,90 retirado (Valença é grátis) → R$ 145,00.
- Telefone: +55 do celular era cortado em 11 dígitos. Corrigido no campo e no servidor.
  Jonathan (users 9, 10, 13 e 3 pedidos) recuperado para (47) 98479-4413 pelos outros cadastros dele.
  Manoel (55) 75988-1848 e Josemary (55) 75988-0134 sem fonte para recuperar.
- Endereço 7 (Manoel) refeito: Rua Manoel Garrincha, 26 · Boa Vista do Tupim/BA · 46850-000;
  PED-26842283 e PED-26550228 ficaram com frete a combinar (108,00 e 54,00).
- Painel › Não finalizadas; status "Separado" (migração orders 0009); som de pedido novo.
- Estorno parcial reconfirmava o pedido (webhook cielo.25): guarda `ja_confirmado`;
  pagamento 39 voltou a estorno_parcial.
- SiteConfig.whatsapp = 557599796559; balão de dúvidas independe de whatsapp_contato_ativo.
- Backups: antes-frete-a-combinar-20261229, antes-separado-20261229. Testes: 603 + novos OK.
- da636a7: aviso ao entrar no site (SiteConfig.aviso_entrada_*, migração core 0037), 1x/dia por
  visitante, botão do WhatsApp; fora do checkout, Pix e painel. Backup antes-aviso-entrada-20261229.
  Corrigido teste do WhatsApp desligado, que falhava desde 64ad381 por causa do botão de dúvidas.

## 02/01/2027 — Compartilhar produto (commit 9aba40d)

- Página do produto: caixa "Compartilhe este produto" com o link (copiar), WhatsApp, Facebook e
  "Mais opções" (menu do celular, só onde existe). Link sempre https://agrocampo.online/produto/…
- Cartão da vitrine: botão redondo de compartilhar (menu do celular; no computador copia o link).
- Sem migração. Backup antes-compartilhar-20270102. Testes catalog + core: 265 OK.
