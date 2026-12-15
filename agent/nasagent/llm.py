"""Interpretacao de mensagens pelo modelo local (Ollama no PC).

Mesma linha do InvestAgent: o modelo so classifica e extrai, com saida em
JSON de formato fixo; quem decide o que vale e o codigo. O valor devolvido
precisa estar escrito na mensagem (trava de numeros), e conta e categoria
precisam existir no nasFinance. Qualquer coisa fora disso vira pergunta ao
usuario, nunca um lancamento adivinhado.
"""

import json
from decimal import Decimal, InvalidOperation

from . import web
from .fastpath import EXPENSE, INCOME, NEEDS_ACCOUNT, TZ, Proposal, Unresolved, amounts_in

# Carregar o modelo a frio levou ~130 s na fase A0; abaixo disso a primeira
# mensagem depois de ligar o PC falharia por timeout.
CHAT_TIMEOUT = 240

SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": ["lancamento", "pergunta", "outro"]},
        "flow": {"type": "string", "enum": [EXPENSE, INCOME]},
        "amount": {"type": ["number", "null"]},
        "category": {"type": ["string", "null"]},
        "account": {"type": ["string", "null"]},
    },
    "required": ["intent", "flow", "amount", "category", "account"],
}

PROMPT = """Voce le mensagens curtas de uma pessoa sobre o proprio dinheiro e devolve so JSON.
intent: "lancamento" quando a mensagem registra um gasto ou uma entrada de dinheiro;
"pergunta" quando pede informacao; "outro" no resto.
flow: EXPENSE para gasto, INCOME para dinheiro recebido.
amount: o valor exatamente como escrito na mensagem, em numero. Nunca calcule nem invente;
se nao houver valor escrito, use null.
category: um nome da lista da direcao certa, ou null se nenhum servir.
account: um nome da lista de contas, ou null se a mensagem nao disser.
Categorias de gasto: {expense}
Categorias de entrada: {income}
Contas: {accounts}"""


class OllamaError(RuntimeError):
    pass


class Question:
    """A mensagem e uma pergunta; respostas ainda dependem do token de leitura."""

    def __init__(self, text):
        self.text = text


class OllamaClient:
    def __init__(self, url, model, transport=web.urllib_transport):
        self._url = url.rstrip("/")
        self._model = model
        self._transport = transport

    def is_up(self):
        try:
            status, _ = web.call(self._transport, "GET", self._url + "/api/version", timeout=3)
        except web.TransportError:
            return False
        return status == 200

    def unload(self):
        """Tira o modelo da GPU para devolver o PC livre (keep_alive 0)."""
        web.call(self._transport, "POST", self._url + "/api/generate",
                 payload={"model": self._model, "keep_alive": 0}, timeout=30)

    def interpret(self, text, sent_at, options, *, default_account=None):
        if sent_at.tzinfo is None:
            raise ValueError("sent_at precisa ter fuso horario")
        system = PROMPT.format(
            expense=", ".join(options.expense_categories),
            income=", ".join(options.income_categories),
            accounts=", ".join(options.accounts))
        status, data = web.call(self._transport, "POST", self._url + "/api/chat", payload={
            "model": self._model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}],
            "stream": False,
            "format": SCHEMA,
            # think=false: na fase A0 a mediana caiu para 4,5 s sem perder acerto.
            "think": False,
            "options": {"temperature": 0},
            "keep_alive": "10m",
        }, timeout=CHAT_TIMEOUT)
        if status != 200 or not isinstance(data, dict):
            raise OllamaError("Ollama respondeu %s" % status)
        try:
            answer = json.loads(data["message"]["content"])
        except (KeyError, TypeError, ValueError):
            raise OllamaError("resposta do modelo fora do formato") from None
        return validate(answer, text, sent_at, options, default_account=default_account)


def validate(answer, text, sent_at, options, *, default_account=None):
    """Transforma a resposta do modelo em lancamento, pergunta ou duvida."""
    if not isinstance(answer, dict):
        return Unresolved("resposta do modelo fora do formato")
    intent = answer.get("intent")
    if intent == "pergunta":
        return Question(text)
    if intent != "lancamento":
        return Unresolved("nao entendi como lancamento")

    flow = answer.get("flow")
    if flow not in (EXPENSE, INCOME):
        return Unresolved("nao entendi se e gasto ou entrada")

    amount = _decimal(answer.get("amount"))
    written = [a for a in amounts_in(text) if a is not None]
    if amount is None or amount <= 0 or amount not in written:
        # Trava de numeros: valor que nao esta na mensagem nao entra.
        return Unresolved("valor nao confere com a mensagem")

    categories = options.income_categories if flow == INCOME else options.expense_categories
    category = _canonical(answer.get("category"), categories)
    if answer.get("category") and category is None:
        return Unresolved("categoria fora da lista: %s" % answer.get("category"))

    account = _canonical(answer.get("account"), options.accounts)
    if answer.get("account") and account is None:
        return Unresolved("conta fora da lista: %s" % answer.get("account"))
    account = account or default_account

    proposal = Proposal(
        amount=amount.quantize(Decimal("0.01")),
        flow=flow,
        account=account,
        category=category,
        occurred_on=sent_at.astimezone(TZ).date(),
        description=text.strip()[:200],
    )
    if account is None:
        return Unresolved(NEEDS_ACCOUNT, partial=proposal)
    return proposal


def _decimal(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _canonical(name, names):
    """Nome exato da lista (ignora maiusculas/espacos), ou None."""
    if not isinstance(name, str):
        return None
    wanted = name.strip().casefold()
    for candidate in names:
        if candidate.casefold() == wanted:
            return candidate
    return None
