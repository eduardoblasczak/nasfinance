# agent — lançamento por mensagem

Regras puras do agente descrito em [`MESSAGE_ENTRY.md`](../MESSAGE_ENTRY.md). Python 3.13, só a
biblioteca padrão, sem rede.

- `nasagent/fastpath.py`: resolve mensagens simples ("gastei 50 no mercado nubank") em um corpo
  de `POST /api/v1/quick-entry`, ou diz por que não resolve.
- `nasagent/power.py`: quando acordar o PC e quando desligar.
- `nasagent/insights.py`: desvios de gasto da semana e do mês, tetos estourados, e quais viram
  alerta na hora.

Testes (dentro de `agent/`):

```powershell
py -3.13 -m unittest discover -s tests -t .
```

Os testes usam só nomes fictícios.
