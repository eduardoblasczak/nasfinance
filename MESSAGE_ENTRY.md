# Lançamento por mensagem — proposta

> **Status: proposta.** Só as regras puras existem (`agent/`, com testes). Nada roda em produção,
> nada mudou no backend. As decisões em aberto estão na seção 6.

A ideia: mandar "gastei 50 no mercado" pelo Telegram, em texto ou áudio, e o lançamento entrar
com o valor, a categoria, a conta e a data certos. Depois, perguntar "quanto gastei com mercado
este mês?" pelo mesmo chat. A IA roda no PC (Ollama, a mesma base do InvestAgent); o servidor
caseiro liga o PC por Wake on LAN quando precisa e o PC desliga sozinho ao terminar.

---

## 1. O que a realidade impõe

### 1.1 Acordar o PC custa cerca de 3 minutos

Boot do Windows mais a carga do modelo a frio. A carga foi medida na Fase A0 do InvestAgent:
~130 s para o `qwen3.5:9b` subir na RTX 3050. O boot não foi medido.

**Consequência:** o servidor responde na hora ("recebi, lançando"), e o resultado chega depois.
O Telegram é assíncrono, então isso funciona; uma tela esperando a resposta não funcionaria.

### 1.2 A maioria das mensagens não precisa de IA

"50 mercado nubank", "gastei 32,90 no delivery", "recebi 1.500 de salário". Valor, nome de
categoria e nome de conta já cadastrados resolvem por regra, no servidor, em milissegundos.
Ligar um PC de jogo por 3 minutos para isso é desproporcional.

**Consequência:** um **caminho rápido** (`agent/nasagent/fastpath.py`) tenta primeiro. Só o que
ele não resolve com certeza vai para o modelo: valor por extenso, dois números, apelidos
("ifood" para Delivery), áudio, perguntas.

### 1.3 O servidor caseiro não roda o modelo

i5-5200U, 4 GB de RAM já divididos com Nextcloud, AdGuard, monitoramento e o resto. Ele roda o
bot, a fila e as regras; o modelo fica no PC.

### 1.4 O PC ligado pode estar ocupado

O modelo ocupa ~6,6 GB dos 8 GB da RTX 3050. Carregar durante um jogo derruba os dois.

**Consequência:** com a GPU ocupada, a mensagem espera na fila (ou o usuário responde a uma
pergunta no chat). O agente nunca disputa a GPU.

### 1.5 O Telegram vê a mensagem

Conversa com bot não tem criptografia ponta a ponta: o servidor do Telegram lê o texto e o áudio.
Não é nuvem de IA (a G-001 do InvestAgent continua respeitada), mas é um terceiro novo vendo
valores e lugares. Precisa ser aceito de propósito, como foi aceito o Cloudflare encerrar o HTTPS.

### 1.6 O endpoint de lançamento já existe

`POST /api/v1/quick-entry` recebe **nomes**, aceita `flow`, `description` e `occurredOn`, e
devolve 422 listando as opções válidas. `GET /api/v1/quick-entry/options` dá as listas. Para
lançar, **não é preciso mudar o backend**.

---

## 2. Arquitetura proposta

```mermaid
flowchart LR
  tg[Telegram] -- long polling --> bot
  subgraph srv[Servidor caseiro]
    bot[Bot + fila SQLite]
    fast[Caminho rápido]
    bot --> fast
  end
  subgraph pc[PC - só quando precisa]
    worker[Worker]
    ollama[Ollama]
    whisper[Transcrição local]
    worker --> ollama
    worker --> whisper
  end
  fast -- resolvido --> api[nasFinance /quick-entry]
  fast -- não resolvido --> q[(fila)]
  bot -. Wake on LAN .-> pc
  worker -- puxa pela Tailscale --> q
  worker -- proposta --> bot
  bot -- valida e lança --> api
```

- **Long polling, sem webhook.** O bot pergunta ao Telegram (`getUpdates`); nada novo exposto na
  internet. Mesma escolha da sincronização da Pluggy (PLUGGY_SYNC.md, 2.1).
- **O PC puxa, o servidor não empurra.** O worker sobe com o Windows e esvazia a fila. O servidor
  não precisa saber se o PC acabou de ligar; só manda o pacote mágico.
- **Quem lança é o servidor**, depois de validar a proposta do modelo. O PC não guarda token do
  nasFinance.

---

## 3. Regras da casa aplicadas aqui

- **A máquina propõe, o usuário decide.** Todo lançamento volta no chat com o que entrou e um
  botão **Desfazer**. Na dúvida (duas categorias possíveis, conta não informada), o bot pergunta
  com botões em vez de adivinhar. Nunca cria categoria nem conta.
- **O modelo não faz conta, e não inventa valor.** O valor lançado precisa aparecer na mensagem
  (ou na transcrição). É a guarda de números do InvestAgent (G-104), aplicada à entrada.
- **Saída do modelo é JSON com formato fixo,** conferido contra as opções do `/options` antes de
  virar requisição. Nome fora da lista = pergunta no chat, não 422 calado.
- **A data é a do envio da mensagem** (campo `date` do Telegram, UTC), convertida para
  America/Sao_Paulo. Nunca a hora do processamento: com o PC desligado a fila pode esperar a noite
  toda, e um gasto das 23:50 não pode cair no dia seguinte. "Ontem" é relativo ao envio.
- **Só o chat do Eduardo.** Lista fixa de ids do Telegram; mensagem de qualquer outro é ignorada
  sem resposta.
- **O agente só desliga o PC que ele mesmo ligou** (`agent/nasagent/power.py`), e só se ninguém
  entrou no Windows depois, a fila está vazia e passaram 10 minutos sem trabalho. Nos outros
  casos ele só descarrega o modelo da GPU.
- **Conciliação com o banco continua funcionando.** Pelo `/quick-entry` o lançamento entra como
  `SHORTCUT`, e a sincronização das 6h já procura duplicata de `SHORTCUT` e `MANUAL`.

---

## 4. Perguntas pelo chat

"Quanto gastei com mercado este mês?" usa ferramentas tipadas e só leitura sobre rotas que já
existem (`/dashboard`, `/analytics/categories`, `/transactions`), com a guarda de números do
InvestAgent na resposta. Essas rotas estão atrás do Access sem token próprio: vai precisar de um
token de serviço com acesso só de leitura a elas. Fica para depois do lançamento funcionar.

---

## 5. O que precisa ser construído

Em ordem, cada item entregável e verificável sozinho.

| # | Peça | Observação |
|---|---|---|
| 1 | Regras puras ✅ | Caminho rápido e política de energia, com testes (`agent/`) |
| 2 | Bot no servidor | Long polling, lista de ids, fila SQLite, resposta "recebi" na hora |
| 3 | Lançar pelo caminho rápido | `POST /quick-entry` com Service Auth + Bearer; confirmação no chat |
| 4 | Desfazer | Rota nova e estreita, ex.: `DELETE /api/v1/quick-entry/{id}` só para `SHORTCUT` das últimas 24 h, em vez de liberar o `DELETE` geral |
| 5 | Worker no PC | Drena a fila, chama o Ollama com formato fixo, devolve a proposta |
| 6 | Wake on LAN e desligamento | Pacote mágico pelo servidor; `shutdown /s /t 60` pelo worker, seguindo `power.py` |
| 7 | Áudio | Transcrição local no PC (whisper.cpp ou faster-whisper); o áudio não sai de casa além do Telegram |
| 8 | Perguntas | Seção 4 |

**O valor aparece no item 3.** Com 1 a 3 prontos, as mensagens simples já lançam sem o PC.

---

## 6. Decisões em aberto

| Id | Pergunta | Opções / recomendação |
|---|---|---|
| M-01 | Aceitar o Telegram como fronteira (1.5)? | Aceitar, registrando aqui. Alternativa sem terceiro: o Atalho do iPhone com ditado e texto livre para uma rota nova |
| M-02 | Onde vive o código | **Recomendo `agent/` aqui**, como a demo. O InvestAgent é só leitura por princípio (G-103) e este agente escreve |
| M-03 | Qual modelo | Reusar o `qwen3.5:9b` (já avaliado) ou um menor que deixe a GPU mais livre. Decidir por avaliação própria, como a A1 do InvestAgent |
| M-04 | Conta padrão | Sem conta na mensagem: usar uma conta padrão ou sempre perguntar com botões |
| M-05 | Origem própria | Manter `SHORTCUT` ou criar `MESSAGE` (migration nova e incluir na detecção de duplicata) para saber de onde veio cada lançamento |

---

## 7. Riscos conhecidos

**Wake on LAN a partir do PC desligado.** A Inicialização Rápida do Windows costuma impedir o
WoL a partir do desligamento completo. Testar antes do item 6.

**Desligar o PC no meio de algo.** Mitigado pela regra de só desligar o que o agente ligou e pelo
aviso de 60 s, que pode ser cancelado (`shutdown /a`).

**Token do bot vazado.** Quem tiver o token lê as mensagens novas. Fica no `.env` do servidor,
fora do Git, e a lista de ids impede que alguém use o bot para lançar.

**Apelidos.** "ifood" não casa com "Delivery". O modelo resolve; uma tabela de apelidos editável
pode tirar esses casos do modelo depois.
