"""Caminho rapido: resolve mensagens simples sem acordar o PC nem chamar o modelo.

"gastei 50 no mercado", "32,90 ifood nubank", "recebi 1.200 de salario" cobrem a maior parte do
uso. Para esses, ligar o PC (boot + carga do modelo, ~3 min) seria desproporcional. Estas regras
rodam no servidor caseiro, que nao tem GPU nem RAM para o modelo.

Principio: na duvida, nao adivinha. Tudo que nao for inequivoco volta como `Unresolved`, com o
motivo, e segue para o modelo local ou para uma pergunta ao usuario. Lancamento errado que parece
certo e pior que uma pergunta a mais (mesma regra da fila de revisao: a maquina propoe, o usuario
decide).

Regras:
- Exatamente um valor na mensagem. Dois numeros ("dia 12, 50 reais") ou nenhum ("cinquenta")
  vao para o modelo.
- Formato brasileiro: 1.234,56 / 50,9 / R$ 50. Ponto com 1 ou 2 casas e decimal (50.90);
  ponto com grupos de 3 e milhar (1.234).
- Direcao pelo verbo: palavras de entrada ("recebi", "salario"...) viram receita; o resto,
  despesa, que e o caso comum (mesmo padrao do Atalho).
- Categoria e conta so por nome cadastrado (lista de GET /api/v1/quick-entry/options), sem
  acento e sem caixa, palavra inteira. Mais de um nome casando e ambiguo. Categoria e opcional
  no lancamento rapido; conta nao: sem conta na mensagem usa `default_account`, se houver.
- Data = dia em que a mensagem foi ENVIADA, no fuso de Sao Paulo, nao o dia do processamento:
  com o PC desligado a fila pode esperar horas, e um gasto das 23:50 nao pode cair no dia seguinte.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")

EXPENSE = "EXPENSE"
INCOME = "INCOME"

# Palavras que indicam dinheiro entrando. Ja normalizadas (sem acento, minusculas).
_INCOME_WORDS = frozenset({"recebi", "ganhei", "salario", "entrou", "reembolso", "rendimento"})

_NUMBER = re.compile(r"(?<![\w.,])(?:r\$\s*)?(\d+(?:[.,]\d+)*)(?![\w])", re.IGNORECASE)


@dataclass(frozen=True)
class Options:
    """Nomes validos, como devolvidos por GET /api/v1/quick-entry/options."""

    accounts: tuple[str, ...]
    expense_categories: tuple[str, ...]
    income_categories: tuple[str, ...]


@dataclass(frozen=True)
class Proposal:
    """Lancamento pronto para POST /api/v1/quick-entry."""

    amount: Decimal
    flow: str
    account: str
    category: str | None
    occurred_on: date
    description: str

    def to_quick_entry(self) -> dict:
        body = {
            "amount": str(self.amount),
            "flow": self.flow,
            "account": self.account,
            "occurredOn": self.occurred_on.isoformat(),
            "description": self.description,
        }
        if self.category is not None:
            body["category"] = self.category
        return body


@dataclass(frozen=True)
class Unresolved:
    """O caminho rapido nao decide; `reason` diz o que faltou.

    Quando so falta a conta, `partial` traz o resto do lancamento (com
    `account=None`), para o bot perguntar a conta com botoes sem chamar a IA.
    """

    reason: str
    partial: Proposal | None = None


NEEDS_ACCOUNT = "conta nao informada"


def amounts_in(text: str) -> list[Decimal | None]:
    """Todos os valores escritos na mensagem; None onde o formato nao e reconhecido.

    Tambem serve de trava de numeros para a IA: o valor que o modelo devolve
    tem de estar nesta lista.
    """
    return [_parse_amount(m.group(1)) for m in _NUMBER.finditer(text)]


def resolve(text: str, sent_at: datetime, options: Options, *, default_account: str | None = None) -> Proposal | Unresolved:
    if sent_at.tzinfo is None:
        # O Telegram manda `date` em segundos UTC; sem fuso nao da para saber o dia certo.
        raise ValueError("sent_at precisa ter fuso horario")

    amounts = amounts_in(text)
    if any(a is None for a in amounts):
        return Unresolved("valor em formato que nao reconheco")
    if len(amounts) == 0:
        return Unresolved("nenhum valor na mensagem")
    if len(amounts) > 1:
        return Unresolved("mais de um numero na mensagem")
    amount = amounts[0]
    if amount <= 0:
        return Unresolved("valor zero")

    words = _normalize(text)
    flow = INCOME if any(w in _INCOME_WORDS for w in words.split()) else EXPENSE

    categories = options.income_categories if flow == INCOME else options.expense_categories
    matched_categories = _matches(words, categories)
    if len(matched_categories) > 1:
        return Unresolved("mais de uma categoria possivel: " + ", ".join(matched_categories))

    matched_accounts = _matches(words, options.accounts)
    if len(matched_accounts) > 1:
        return Unresolved("mais de uma conta possivel: " + ", ".join(matched_accounts))
    account = matched_accounts[0] if matched_accounts else default_account
    proposal = Proposal(
        amount=amount,
        flow=flow,
        account=account,
        category=matched_categories[0] if matched_categories else None,
        occurred_on=sent_at.astimezone(TZ).date(),
        description=text.strip()[:200],
    )
    if account is None:
        return Unresolved(NEEDS_ACCOUNT, partial=proposal)
    return proposal


def _parse_amount(raw: str) -> Decimal | None:
    """Interpreta um numero escrito do jeito brasileiro. None quando e ambiguo ou invalido."""
    if "," in raw:
        integer, _, cents = raw.rpartition(",")
        if "," in integer or not 1 <= len(cents) <= 2:
            return None
        if not _is_thousands(integer):
            return None
        digits = integer.replace(".", "") + "." + cents
    elif "." in raw:
        parts = raw.split(".")
        if len(parts) == 2 and 1 <= len(parts[1]) <= 2:
            digits = raw  # 50.90: decimal com ponto, comum no teclado do celular
        elif _is_thousands(raw):
            digits = raw.replace(".", "")
        else:
            return None
    else:
        digits = raw
    try:
        value = Decimal(digits)
    except InvalidOperation:
        return None
    return value.quantize(Decimal("0.01"))


def _is_thousands(raw: str) -> bool:
    """1.234 ou 12.345.678: primeiro grupo com 1 a 3 digitos, os demais com 3."""
    parts = raw.split(".")
    if len(parts) == 1:
        return raw.isdigit()
    return 1 <= len(parts[0]) <= 3 and all(len(p) == 3 for p in parts[1:])


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    without_accents = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", without_accents).split())


def _matches(words: str, names: tuple[str, ...]) -> list[str]:
    """Nomes cadastrados que aparecem como palavra inteira na mensagem."""
    padded = f" {words} "
    return [name for name in names if (key := _normalize(name)) and f" {key} " in padded]
