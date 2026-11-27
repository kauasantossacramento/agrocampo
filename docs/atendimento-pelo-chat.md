# Atendimento humano pelo chat do site

Pedido de 27/11/2026: o WhatsApp sai de cena por enquanto. O cliente fala com uma pessoa da loja dentro
do próprio site, no mesmo chat da Silvinha.

## Como funciona para o cliente

- **Antes da compra:** o cliente pede "quero falar com um atendente", toca em "Falar com um atendente"
  no chat, ou a Silvinha não sabe responder. Ela pergunta qual é a situação (se ainda não souber) e
  encaminha automaticamente. O chat fica verde, mostra "Atendimento da loja" e, quando alguém assume,
  o nome e a loja de quem responde (ex.: "Carla · Agrocampo Valença").
- **Visitante sem conta:** antes de encaminhar, o chat pede só o nome e, se ele quiser, um telefone ou
  e-mail.
- **Depois da compra:** a página do pedido mostra um cartão animado "Ficou alguma dúvida? Falar com um
  atendente". Alguns segundos depois, a Silvinha mostra um balão "Pedido feito! 🎉". A primeira
  mensagem do cliente já abre a conversa ligada ao pedido.
- **Frete a combinar (ilhas):** ao confirmar o pagamento, a conversa já nasce na fila
  ("Combinar o frete para Boipeba…"), e a loja chama o cliente. Antes da compra, a calculadora mostra
  o botão "Tirar dúvida com um atendente".
- **Item em falta:** com o WhatsApp desligado, a conversa sobre troca ou devolução também já nasce na
  fila.
- **Conversa aberta:** ela continua em qualquer página (sessão) e em outro aparelho depois do login.
  Mensagem nova com o chat fechado aparece como um número sobre a Silvinha, mais um balão com a
  resposta. Cliente logado também recebe no sino (no máximo um aviso a cada 10 minutos).

## Como funciona para a loja

- **Tela:** Painel → **Atendimento**. Fila com "Abertas", "Minhas" e "Encerradas". Quem está
  esperando fica no topo, com ponto vermelho. O selo no menu mostra quantos aguardam. A aba toca um
  "plim" e mostra o número no título.
- **Conversa:** traz o que o cliente já falou com a Silvinha, o assunto resumido por ela, o contato e
  o pedido (com link).
- **Assumir:** qualquer atendente ativo, de qualquer loja, pode assumir, inclusive tirar a conversa
  de outro ("Assumir de Carla"). Responder já assume. "Encerrar" avisa o cliente no chat.
- **Cadastro:** Painel → Conteúdo → **Atendentes do chat**, com nome, e-mail, senha, loja/unidade e
  "pode atender". O atendente entra no painel com o próprio e-mail e só vê a tela de Atendimento. O
  lojista também atende; o cadastro dele é criado sozinho na primeira vez.
- **Online:** a tela do atendente aberta conta como "online" (sinal a cada 5 s, vale 2 min). Sem
  ninguém online, o cliente vê "Equipe fora do chat agora: deixe sua mensagem" e o horário de
  Configurações → Contato → Horário de atendimento.

Tudo funciona por consulta periódica: o cliente consulta a cada 3 s com o chat aberto e a cada 12 s
com ele fechado; o painel, a cada 3 a 5 s. Não há serviço novo no servidor.

## WhatsApp: um interruptor

Fica em **Configurações → Entrega → WhatsApp para os clientes**. Desligado (o padrão) some:

- o balão flutuante e o ícone do rodapé;
- o "Combinar frete pelo WhatsApp" na calculadora, no carrinho e no checkout;
- o botão do WhatsApp na página do pedido;
- o link na notificação de pagamento confirmado.

Os textos que citavam WhatsApp passam a falar do chat do site, e a Silvinha deixa de oferecer o
WhatsApp. Religar devolve tudo como era, sem mexer no número.

Os avisos automáticos de pedido por WhatsApp Web (`whatsapp_auto_ativo`) são outro interruptor e
continuam desligados.

## Código

- `apps/assistant/models.py`: `Atendente`, `Atendimento`, `MensagemAtendimento`.
- `apps/assistant/atendimento.py`: abrir, enviar, assumir, encerrar, fila e serialização.
- `apps/assistant/views.py` (`/assistente/atendimento/…`): endpoints do cliente.
- `apps/dashboard/atendimento_views.py` (`/painel/atendimento/…`): endpoints do painel.
- `static/js/assistente.js`: modo atendente do chat.
- `static/js/atendimento-painel.js`: tela do painel.
- Testes: `apps/assistant/test_atendimento.py`.
