# agent — lançamento por mensagem

Bot do Telegram descrito em [`MESSAGE_ENTRY.md`](../MESSAGE_ENTRY.md). Python 3.13, só a
biblioteca padrão. Roda no servidor caseiro; o modelo roda no PC.

| Arquivo | O que faz |
|---|---|
| `nasagent/fastpath.py` | Resolve mensagens simples ("gastei 50 no mercado nubank") sem modelo |
| `nasagent/llm.py` | Chama o Ollama do PC com formato fixo; valor que não está na mensagem não entra |
| `nasagent/bot.py` | Recebe a mensagem, lança, pergunta a conta com botões, Desfazer, fila da IA |
| `nasagent/power.py` | Quando acordar o PC e quando desligar |
| `nasagent/pc.py` | Roda os comandos de ligar, consultar e desligar o PC, sem shell |
| `nasagent/store.py` | Fila e perguntas em aberto em SQLite, para sobreviver a reinício |
| `nasagent/insights.py` | Desvios de gasto da semana e do mês (ainda não ligado ao bot) |
| `nasagent/config.py` | Lê as variáveis de ambiente e recusa modelo fora da lista |

## Como o bot responde

- **"gastei 50 no mercado nubank"**: lança na hora, sem o PC, e manda um botão **Desfazer**
  (vale por 24 horas).
- **"gastei 50 no mercado"**: pergunta a conta com botões (ou usa `DEFAULT_ACCOUNT`).
- **Mensagem que as regras não resolvem**: vai para a fila, o bot liga o PC se estiver desligado,
  e o modelo interpreta quando o Ollama responder. A data é sempre a do envio.
- **Áudio e perguntas**: por enquanto o bot pede texto e diz que só lança.

## Configurar no servidor

1. Copie `.env.example` para `.env` (o `.env` fica fora do git) e preencha. Nenhum token vai no
   código.
2. Teste uma vez à mão:

   ```bash
   cd agent
   set -a; . ./.env; set +a
   python3 -m nasagent
   ```

3. Para deixar rodando, um serviço do systemd (`/etc/systemd/system/nasagent.service`):

   ```ini
   [Unit]
   Description=nasFinance bot do Telegram
   After=network-online.target

   [Service]
   WorkingDirectory=/opt/nasfinance/agent
   EnvironmentFile=/opt/nasfinance/agent/.env
   ExecStart=/usr/bin/python3 -m nasagent
   Restart=on-failure
   User=nasagent

   [Install]
   WantedBy=multi-user.target
   ```

### O que precisa existir fora do código

- **Telegram**: bot criado no @BotFather; seu id numérico (o @userinfobot mostra) em
  `TELEGRAM_ALLOWED_USER_IDS`.
- **Cloudflare Access**: um service token só para o bot, incluído na política do domínio do
  nasFinance.
- **Backend**: deploy da rota `DELETE /api/v1/quick-entry/{id}` antes de usar o Desfazer.
- **PC**:
  - Wake on LAN ligado na BIOS e nas propriedades da placa de rede; Inicialização Rápida do
    Windows desligada (sem isso o pacote mágico costuma não acordar a máquina).
  - Ollama ouvindo na rede: variável de sistema `OLLAMA_HOST=0.0.0.0` e regra no firewall do
    Windows liberando a porta 11434 **só para o IP do servidor**.
- **Comandos do PC** no servidor:
  - `PC_WAKE_COMMAND`: o Wake on LAN que você já usa.
  - `PC_STATUS_COMMAND` e `PC_SHUTDOWN_COMMAND` (opcionais): via OpenSSH no Windows. O de status
    precisa imprimir `{"user_session_active": ..., "gpu_busy": ...}`. Sem ele o bot nunca desliga
    o PC, só tira o modelo da GPU.

## Testes

Dentro de `agent/`:

```powershell
py -3.13 -m unittest discover -s tests -t .
```

Os testes usam só nomes fictícios e trocam Telegram, nasFinance, Ollama e PC por versões falsas.
