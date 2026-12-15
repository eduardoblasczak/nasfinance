"""Analise proativa: acha os desvios de gasto que valem uma mensagem.

As contas sao feitas aqui, por regra, e nao pelo modelo (regra do InvestAgent: o modelo nao faz
conta). O modelo so redige o resumo semanal a partir da lista de `Insight`, e a guarda de numeros
confere que cada valor do texto veio daqui.

Duas saidas, com pesos diferentes:
- Resumo semanal: todos os desvios acima do limiar, num horario fixo. Liga o PC uma vez por semana.
- Alerta na hora: so desvio grande ou teto estourado, com texto de modelo pronto, sem ligar o PC.
  Cada alerta sai no maximo uma vez por periodo (`new_alerts`), para nao virar ruido.

Comparacoes justas (mesma ideia de /analytics/categories, ver ANALYTICS.md):
- Mes: gasto do dia 1 ate hoje contra a media dos meses anteriores no mesmo trecho
  (`averageToDate`, que o backend ja calcula). Antes do dia 7 nao compara: poucos dias, muito ruido.
- Semana: segunda ate hoje contra a media das semanas anteriores no mesmo trecho (segunda ate o
  mesmo dia da semana). So compara categoria que aparece em pelo menos 3 das semanas de base;
  gasto esporadico (presente de aniversario, IPVA) nao tem "normal" para comparar.

Limiares sao minimos em proporcao E em reais: +60% em cafe de R$ 10 nao merece mensagem.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable

ZERO = Decimal("0")
CENTS = Decimal("0.01")

MONTH_MIN_DAY = 7
MONTH_RATIO = Decimal("1.5")
MONTH_MIN_EXTRA = Decimal("100")
MONTH_ALERT_RATIO = Decimal("2")
MONTH_ALERT_MIN_EXTRA = Decimal("200")

WEEK_BASE_WEEKS = 8
WEEK_MIN_WEEKS_SEEN = 3
WEEK_RATIO = Decimal("1.5")
WEEK_MIN_EXTRA = Decimal("50")
WEEK_ALERT_RATIO = Decimal("2")
WEEK_ALERT_MIN_EXTRA = Decimal("100")


@dataclass(frozen=True)
class Insight:
    kind: str  # "month_above" | "week_above" | "budget_over"
    period: str  # "2026-12" para mes; "2026-W51" para semana
    category: str
    current: Decimal
    reference: Decimal  # media no mesmo trecho, ou o teto
    extra: Decimal  # current - reference
    pct: int | None  # aumento em %, arredondado; None quando a referencia e zero
    alert: bool

    @property
    def key(self) -> tuple[str, str, str]:
        """Identidade do alerta: um por tipo, categoria e periodo."""
        return (self.kind, self.category, self.period)


def month_insights(trends: dict) -> list[Insight]:
    """Desvios do mes corrente, a partir do JSON de GET /api/v1/analytics/categories."""
    if trends["throughDay"] < MONTH_MIN_DAY:
        return []
    found = []
    for row in trends["rows"]:
        current = _dec(row["current"])
        average = _dec(row["averageToDate"])
        if average <= ZERO:
            continue  # categoria nova ou adiantada: o backend ja marca, nao e "gastou demais"
        insight = _above(
            "month_above", trends["month"], row["categoryName"] or "Sem categoria", current, average,
            MONTH_RATIO, MONTH_MIN_EXTRA, MONTH_ALERT_RATIO, MONTH_ALERT_MIN_EXTRA,
        )
        if insight:
            found.append(insight)
    return _ranked(found)


def budget_insights(pace: dict) -> list[Insight]:
    """Tetos ja estourados, a partir de GET /api/v1/analytics/budget-pace.

    So `OVER` vira insight. `WARN` e projecao ("no ritmo atual"), boa para a tela, fraca para
    interromper alguem no celular.
    """
    found = []
    for row in pace["rows"]:
        if row["status"] != "OVER":
            continue
        spent, budget = _dec(row["spent"]), _dec(row["budget"])
        found.append(Insight("budget_over", pace["month"], row["categoryName"], spent, budget,
                             spent - budget, _pct(spent, budget), alert=True))
    return _ranked(found)


def week_insights(transactions: Iterable[dict], today: date) -> list[Insight]:
    """Desvios da semana corrente, a partir de lancamentos no formato de TransactionDto (JSON).

    `transactions` precisa cobrir de `WEEK_BASE_WEEKS` semanas atras ate hoje.
    """
    monday = today - timedelta(days=today.weekday())
    span = today.weekday()  # 0 = so a segunda; 6 = semana inteira
    year, week, _ = today.isocalendar()
    period = f"{year}-W{week:02d}"

    current: dict[str, Decimal] = {}
    base: dict[str, list[Decimal]] = {}
    for t in transactions:
        if t["flow"] != "EXPENSE" or t.get("reviewStatus") == "IGNORED":
            continue  # mesma regra de toda agregacao do app: ignorados nao contam
        day = date.fromisoformat(t["occurredOn"])
        week_start = day - timedelta(days=day.weekday())
        if (day - week_start).days > span:
            continue  # fora do trecho comparavel (ex.: sabado de uma semana passada numa quarta)
        weeks_ago = (monday - week_start).days // 7
        category = t.get("categoryName") or "Sem categoria"
        amount = _dec(t["amount"])
        if weeks_ago == 0:
            current[category] = current.get(category, ZERO) + amount
        elif 1 <= weeks_ago <= WEEK_BASE_WEEKS:
            slots = base.setdefault(category, [ZERO] * WEEK_BASE_WEEKS)
            slots[weeks_ago - 1] += amount

    found = []
    for category, spent in current.items():
        weeks = base.get(category, [])
        if sum(1 for w in weeks if w > ZERO) < WEEK_MIN_WEEKS_SEEN:
            continue
        average = sum(weeks, ZERO) / WEEK_BASE_WEEKS
        insight = _above(
            "week_above", period, category, spent, average,
            WEEK_RATIO, WEEK_MIN_EXTRA, WEEK_ALERT_RATIO, WEEK_ALERT_MIN_EXTRA,
        )
        if insight:
            found.append(insight)
    return _ranked(found)


def new_alerts(insights: Iterable[Insight], already_sent: set[tuple[str, str, str]]) -> list[Insight]:
    """Alertas que ainda nao foram mandados neste periodo."""
    return [i for i in insights if i.alert and i.key not in already_sent]


def alert_text(insight: Insight) -> str:
    """Texto pronto do alerta na hora. Sem modelo: o PC nao precisa ligar para isso."""
    if insight.kind == "budget_over":
        return (f"{insight.category}: {brl(insight.current)} neste mês, "
                f"{brl(insight.extra)} acima do teto de {brl(insight.reference)}.")
    when = "nesta semana" if insight.kind == "week_above" else "neste mês"
    pct = f" (+{insight.pct}%)" if insight.pct is not None else ""
    return (f"{insight.category}: {brl(insight.current)} {when}, "
            f"{brl(insight.extra)} acima da sua média no mesmo período{pct}.")


def brl(value: Decimal) -> str:
    """R$ 1.234,56: o mesmo formato da interface."""
    q = value.quantize(CENTS, rounding=ROUND_HALF_UP)
    sign = "-" if q < 0 else ""
    integer, _, cents = f"{abs(q):.2f}".partition(".")
    groups = []
    while len(integer) > 3:
        groups.insert(0, integer[-3:])
        integer = integer[:-3]
    groups.insert(0, integer)
    return f"{sign}R$ {'.'.join(groups)},{cents}"


def _above(kind, period, category, current, average, ratio, min_extra, alert_ratio, alert_min_extra):
    extra = current - average
    if current < average * ratio or extra < min_extra:
        return None
    alert = current >= average * alert_ratio and extra >= alert_min_extra
    return Insight(kind, period, category, current.quantize(CENTS), average.quantize(CENTS, rounding=ROUND_HALF_UP),
                   extra.quantize(CENTS, rounding=ROUND_HALF_UP), _pct(current, average), alert)


def _pct(current: Decimal, reference: Decimal) -> int | None:
    if reference <= ZERO:
        return None
    return int(((current - reference) / reference * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _ranked(insights: list[Insight]) -> list[Insight]:
    """Maior excesso em reais primeiro: e o que mais mexe no mes."""
    return sorted(insights, key=lambda i: i.extra, reverse=True)


def _dec(value) -> Decimal:
    # JSON traz numero; str evita herdar o erro binario do float (0.1 + 0.2).
    return Decimal(str(value))
