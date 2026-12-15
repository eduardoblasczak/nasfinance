# Lançamento por mensagem — proposta

> **Status: aprovado, em implementação.** Telegram, código neste repositório e `qwen3.5:9b`
> decididos em 15/12/2026 (seção 7). O bot existe (`agent/`, com testes) e o backend ganhou a rota
> de desfazer. Nada roda em produção ainda: falta configurar o servidor e o PC (seção 9).

A ideia: mandar "gastei 50 no mercado" pelo Telegram, em texto ou áudio, e o lançamento entrar
com o valor, a categoria, a conta e a data certos. Depois, perguntar "quanto gastei com mercado
este mês?" pelo mesmo chat, e receber dele, sem pedir, um aviso quando um gasto fugir do normal. A IA roda no PC (Ollama, a mesma base do InvestAgent); o servidor
caseiro liga o PC por Wake on LAN quando precisa e desliga o PC ao terminar, se foi ele quem ligou.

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

## 2. Arquitetura

```mermaid
flowchart LR
  tg[Telegram] -- long polling --> bot
  subgraph srv[Servidor caseiro]
    bot[Bot + fila SQLite]
    fast[Caminho rápido]
    bot --> fast
  end
  subgraph pc[PC - só quando precisa]
    ollama[Ollama qwen3.5:9b]
  end
  fast -- resolvido --> api[nasFinance /quick-entry]
  fast -- não resolvido --> q[(fila)]
  bot -. comando de Wake on LAN .-> pc
  bot -- chama pela rede de casa ou Tailscale --> ollama
  bot -- valida e lança --> api
```

- **Long polling, sem webhook.** O bot pergunta ao Telegram (`getUpdates`); nada novo exposto na
  internet. Mesma escolha da sincronização da Pluggy (PLUGGY_SYNC.md, 2.1).
- **O servidor orquestra tudo.** Na implementação, o bot chama o Ollama do PC pela rede em vez de
  manter um worker rodando no Windows: uma peça a menos para instalar no PC. O bot vê que o PC
  ligou quando o Ollama responde, e consulta se há alguém logado ou a GPU ocupada por um comando
  configurável (seção 9).
- **Quem lança é o servidor**, depois de validar a resposta do modelo. O PC não guarda token do
  nasFinance.
- **Ligar e desligar são comandos do servidor** (`PC_WAKE_COMMAND`, `PC_SHUTDOWN_COMMAND`): o bot
  reaproveita o Wake on LAN que já existe em vez de reimplementar.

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

## 5. Análise proativa

"Você gastou muito com delivery nesta semana." O app já sabe calcular isso: a página de Análises
compara o mês com a média no mesmo trecho (`/analytics/categories`) e acompanha os tetos
(`/analytics/budget-pace`). O que falta é **avisar**, e avisar pouco.

### 5.1 Quem calcula e quem escreve

As contas são feitas por regra (`agent/nasagent/insights.py`), no servidor caseiro, sem o modelo.
O modelo só **redige** o resumo a partir da lista de desvios já calculados, e a guarda de números
confere que cada valor do texto veio dessa lista. Um modelo de 9B somando gastos erra com
confiança, e número errado sobre dinheiro é o pior erro possível aqui.

### 5.2 Dois ritmos

| Saída | Quando | Precisa do PC? | O que entra |
|---|---|---|---|
| **Resumo semanal** | Domingo à noite (horário fixo, configurável) | Sim, uma vez por semana | Todos os desvios acima do limiar, da semana e do mês, e os tetos estourados; o modelo escreve o texto e pode sugerir onde olhar |
| **Alerta na hora** | Depois de cada lançamento e na sincronização das 6h | **Não**: texto de modelo pronto | Só desvio grande (o dobro da média e um mínimo em reais) ou teto estourado |

Cada alerta sai **no máximo uma vez por categoria e período** (`new_alerts`). O mesmo "Delivery
acima do normal" não volta a cada pedido da semana.

### 5.3 Comparações justas

- **Mês:** dia 1 até hoje contra a média dos meses anteriores **no mesmo trecho**, o mesmo
  `averageToDate` da página de Análises. Antes do dia 7 não compara: poucos dias, muito ruído.
- **Semana:** segunda até hoje contra a média das 8 semanas anteriores **no mesmo trecho** (numa
  quarta, de segunda a quarta de cada semana). Só compara categoria que apareceu em pelo menos 3
  dessas semanas: gasto esporádico (presente, IPVA) não tem "normal".
- **Limiar duplo:** proporção **e** reais. Resumo a partir de +50% e R$ 100 no mês (R$ 50 na
  semana); alerta a partir do dobro e R$ 200 no mês (R$ 100 na semana). +60% num café de R$ 10 não
  merece mensagem.
- Categoria nova não é "gastou demais": o backend já a marca como nova, e o resumo pode citá-la
  sem tom de alerta.
- Mesmas regras de toda agregação: só despesas, ignorados fora, direção pelo `flow`.

### 5.4 O tom

Descreve o fato e onde olhar ("Delivery: R$ 330,00 nesta semana, R$ 170,00 acima da sua média");
não dá bronca. Se três semanas seguidas pedirem o mesmo aviso, o resumo pode sugerir um teto para
a categoria, que só passa a valer se você criar pela tela.

### 5.5 O que fica para depois

A semana é calculada no servidor caseiro a partir de `/transactions` (com ~80 lançamentos por mês,
nove semanas cabem com folga). Se o volume crescer, vira uma rota de análise no backend, com a
agregação no banco como as outras. As rotas de leitura precisam do mesmo token de serviço da
seção 4.

---

## 6. O que precisa ser construído

Em ordem, cada item entregável e verificável sozinho.

| # | Peça | Observação |
|---|---|---|
| 1 | Regras puras ✅ | Caminho rápido, política de energia e desvios de gasto, com testes (`agent/`) |
| 2 | Bot no servidor ✅ | Long polling, lista de ids, fila SQLite, resposta na hora (`agent/nasagent/bot.py`) |
| 3 | Lançar pelo caminho rápido ✅ | `POST /quick-entry` com Service Auth + Bearer; confirmação no chat; conta perguntada com botões |
| 4 | Desfazer ✅ | `DELETE /api/v1/quick-entry/{id}`, só origem `SHORTCUT` e até 24 h (404 ou 409 fora disso) |
| 5 | Modelo pelo servidor ✅ | O bot chama o Ollama do PC com formato fixo e trava de números (`llm.py`) |
| 6 | Wake on LAN e desligamento ✅ | Comandos configuráveis (`pc.py`), seguindo `power.py`; falta ligar no servidor (seção 9) |
| 7 | Áudio | Transcrição local no PC (whisper.cpp ou faster-whisper); por enquanto o bot pede texto |
| 8 | Perguntas | Seção 4; por enquanto o bot responde que só lança |
| 9 | Alerta na hora | Desvios grandes e tetos estourados, texto pronto, um por período (seção 5) |
| 10 | Resumo semanal | Horário fixo, acorda o PC, o modelo redige a partir dos desvios (seção 5) |

**O valor aparece no item 3.** Com 1 a 3 prontos, as mensagens simples já lançam sem o PC.

---

## 7. Decisões

| Id | Pergunta | Estado |
|---|---|---|
| M-01 | Aceitar o Telegram como fronteira (1.5) | **Decidida em 15/12/2026:** Telegram, por enquanto. A conversa com o bot não tem criptografia ponta a ponta; isso foi aceito |
| M-02 | Onde vive o código | **Decidida em 15/12/2026:** `agent/` neste repositório. É uma função do próprio nasFinance; o InvestAgent continua só leitura (G-103) |
| M-03 | Qual modelo | **Decidida em 15/12/2026:** `qwen3.5:9b`, o mesmo já avaliado na A0 do InvestAgent |
| M-04 | Conta padrão | **Padrão adotado, fácil de mudar:** sem conta na mensagem, o bot pergunta com botões das contas ativas. `default_account` no caminho rápido já aceita uma conta fixa; basta configurar |
| M-05 | Origem própria | **Padrão adotado, fácil de mudar:** fica `SHORTCUT` por enquanto, sem migration. Criar `MESSAGE` depois exige a migration e incluir a origem na detecção de duplicata |
| M-06 | Horário do resumo semanal | **Padrão adotado:** domingo às 20:00, configurável |

---

## 8. Riscos conhecidos

**Wake on LAN a partir do PC desligado.** A Inicialização Rápida do Windows costuma impedir o
WoL a partir do desligamento completo. Testar antes do item 6.

**Desligar o PC no meio de algo.** Mitigado pela regra de só desligar o que o agente ligou e pelo
aviso de 60 s, que pode ser cancelado (`shutdown /a`).

**Token do bot vazado.** Quem tiver o token lê as mensagens novas. Fica no `.env` do servidor,
fora do Git, e a lista de ids impede que alguém use o bot para lançar.

**Alerta virar ruído.** Limiar duplo, um alerta por categoria e período, e alerta só para o
dobro da média. Se ainda assim incomodar, os limiares são constantes no topo de `insights.py`.

**Apelidos.** "ifood" não casa com "Delivery". O modelo resolve; uma tabela de apelidos editável
pode tirar esses casos do modelo depois.

---

## 9. Como ligar no servidor

O passo a passo, com as variáveis, está em [`agent/README.md`](agent/README.md). Resumo do que
depende de você, fora do código:

1. Criar o bot no @BotFather e guardar o token só no `.env` do servidor.
2. Descobrir o seu id numérico do Telegram para `TELEGRAM_ALLOWED_USER_IDS`.
3. Criar um service token no Cloudflare Access só para o bot e incluí-lo na política do domínio.
4. No PC: Wake on LAN ligado na BIOS e na placa de rede, Inicialização Rápida do Windows
   desligada, e o Ollama ouvindo na rede (`OLLAMA_HOST=0.0.0.0`) com o firewall do Windows
   liberando a porta 11434 só para o IP do servidor.
5. No servidor: apontar `PC_WAKE_COMMAND` para o Wake on LAN que já existe e, se quiser o
   desligamento automático, configurar o OpenSSH no Windows para `PC_STATUS_COMMAND` e
   `PC_SHUTDOWN_COMMAND`. Sem o comando de status, o bot nunca desliga o PC.
6. Fazer o deploy do backend com a rota de desfazer antes de ligar o bot.
