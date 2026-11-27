# Frete por localidade

## Onde editar os valores

**Painel → Conteúdo → Entrega → Cidades atendidas.** Cada opção do seletor é uma cidade
cadastrada ali, com:

- **Valor do frete**: o preço da tabela.
- **Frete grátis acima de**: nas cidades novas fica em `0`, ou seja, desligado. Assim o cliente vê exatamente o valor da tabela. Se ficar vazio, vale o frete grátis global da loja.
- **Entrega só no centro**: faz a opção aparecer como "Cidade – Centro" e mostra o aviso "Entregamos apenas no centro da cidade. Moradores da zona rural retiram o pedido no centro."
- **Frete a combinar**: no lugar de um valor aparece "Frete a combinar", junto com o botão "Combinar frete pelo WhatsApp".
- **Ordem** e **Atende esta cidade**: controlam a posição na lista e se a opção aparece.

A carga inicial está em `apps/shipping/migrations/0003_frete_por_localidade.py`. Valença não é
alterada e continua com a regra que já tinha. Igrapiúna não entra na lista.

O **pedido mínimo para entrega** (R$ 50,00) fica em **Painel → Configurações → Regras da loja**.
Se for `0`, o mínimo fica desligado.

## Mesmo frete no produto, no carrinho e no checkout

A localidade escolhida na calculadora do produto, ou no seletor do carrinho, fica guardada no
próprio carrinho (`Carrinho.cidade_frete`). A partir daí:

- O carrinho usa essa localidade.
- O checkout já marca o endereço do cliente que fica nessa cidade.
- Trocar o endereço no checkout atualiza o frete e o total do resumo na hora.
- O pedido é fechado com o frete do endereço marcado, que é o mesmo valor mostrado no resumo.

Se o cliente escolheu uma cidade e não tem endereço lá, o checkout avisa e pede que ele cadastre um.

## Decisão: ilhas fecham o pedido com o frete pendente

Para as opções "A combinar" (Galeão, Gamboa, Morro de São Paulo, Garapuá e Boipeba), o pedido
fecha normalmente no site e o cliente paga só os produtos. O pedido fica marcado com
`frete_a_combinar` e o frete aparece como "A combinar" no carrinho, no checkout, no pagamento, no
pedido do cliente e no painel. O total traz a indicação "(sem o frete)".

O valor e o dia da travessia são combinados **pelo chat do site, depois da compra**: ao confirmar o
pagamento, a conversa já nasce na fila de Atendimento do painel (veja `docs/atendimento-pelo-chat.md`).
Antes de comprar, o cliente pode tirar dúvidas com um atendente pelo mesmo chat.

Com o WhatsApp religado no painel, o botão volta a abrir:

    https://wa.me/5575999796559?text=Olá! Quero combinar o frete para <localidade>. Produto: <nome>, quantidade <qtd>.

**Por que essa opção:** a plataforma já guarda o frete no pedido, e para fechar sem frete bastou
um campo novo. Mandar o pedido inteiro para o WhatsApp faria a loja perder o pagamento online, a
baixa de estoque e o acompanhamento do pedido.

**Em aberto:** a cobrança do frete continua manual, fora do site (Pix ou na entrega).

## Pedido mínimo

Hoje todo pedido do site é entregue, porque a loja não tem opção de retirada. Por isso o mínimo
vale para todos os pedidos. Ele é conferido em três pontos:

- **Carrinho:** aviso e botão de finalizar desativado.
- **Checkout:** aviso e botão desativado.
- **Servidor:** `criar_pedido_do_carrinho` levanta `PedidoAbaixoDoMinimo`. Nem um POST montado à mão consegue fechar o pedido.

A conta usa o **subtotal dos produtos**, a mesma linha "Subtotal" que aparece no resumo.

## WhatsApp da loja

Desde 27/11/2026, o WhatsApp está **desligado** no site (Configurações → Entrega → WhatsApp para os
clientes). Quando religado, os links usam o número de **Configurações → Contato → WhatsApp**. Enquanto ele estiver vazio,
usam `5575999796559` (`WHATSAPP_PADRAO` em `apps/shipping/models.py`).

## Pendências da loja

- **Nilo Peçanha:** confirmar se o frete é R$ 15,00 (o valor cadastrado) ou R$ 18,00.
- **Zona rural de Valença:** confirmar se existe alguma regra. Hoje vale a regra de Valença para qualquer endereço da cidade.
