import unittest
from datetime import date, timedelta
from decimal import Decimal

from nasagent.insights import (
    alert_text,
    brl,
    budget_insights,
    month_insights,
    new_alerts,
    week_insights,
)


def row(name, current, average):
    return {"categoryName": name, "current": current, "averageToDate": average}


def trends(rows, through_day=15):
    return {"month": "2026-12", "throughDay": through_day, "rows": rows}


class MonthTest(unittest.TestCase):
    def test_flags_only_what_is_above_in_ratio_and_in_reais(self):
        found = month_insights(trends([
            row("Lazer", 600, 250),  # +140%, +R$ 350: alerta
            row("Mercado", 480, 270),  # +78%, +R$ 210: resumo, nao alerta (menos que o dobro)
            row("Delivery", 330, 200),  # +65%, +R$ 130: resumo
            row("Cafe", 30, 12),  # +150%, mas so R$ 18: ruido
            row("Transporte", 210, 200),  # normal
        ]))
        self.assertEqual([(i.category, i.alert) for i in found], [("Lazer", True), ("Mercado", False), ("Delivery", False)])
        self.assertEqual((found[1].extra, found[1].pct), (Decimal("210.00"), 78))

    def test_too_early_in_the_month(self):
        self.assertEqual(month_insights(trends([row("Mercado", 480, 100)], through_day=5)), [])

    def test_new_category_is_not_overspending(self):
        self.assertEqual(month_insights(trends([row("Viagem", 900, 0)])), [])


class BudgetTest(unittest.TestCase):
    def test_only_over_becomes_an_alert(self):
        pace = {"month": "2026-12", "rows": [
            {"categoryName": "Lazer", "spent": 650, "budget": 500, "status": "OVER"},
            {"categoryName": "Mercado", "spent": 300, "budget": 800, "status": "WARN"},
        ]}
        found = budget_insights(pace)
        self.assertEqual([(i.category, i.extra, i.alert) for i in found], [("Lazer", Decimal("150"), True)])


def tx(day, amount, category="Delivery", flow="EXPENSE", review="NONE"):
    return {"occurredOn": day.isoformat(), "amount": amount, "categoryName": category,
            "flow": flow, "reviewStatus": review}


# Quarta-feira, 16/12/2026. A semana comparavel e segunda e terca e quarta.
WED = date(2026, 12, 16)
MON = WED - timedelta(days=2)


class WeekTest(unittest.TestCase):
    def history(self, amount=40, weeks=8, weekday=1):
        """Um gasto por semana, sempre na terca, nas semanas anteriores."""
        return [tx(MON - timedelta(weeks=w) + timedelta(days=weekday), amount) for w in range(1, weeks + 1)]

    def test_week_above_average_for_the_same_span(self):
        found = week_insights(self.history() + [tx(MON, 90), tx(WED, 80)], WED)
        self.assertEqual(len(found), 1)
        i = found[0]
        self.assertEqual((i.kind, i.period, i.current, i.reference, i.alert), ("week_above", "2026-W51", Decimal("170.00"), Decimal("40.00"), True))

    def test_days_after_today_in_past_weeks_do_not_count(self):
        # Gastos de sabado nas semanas passadas nao entram na media de uma quarta.
        saturdays = self.history(weekday=5, amount=500)
        found = week_insights(self.history() + saturdays + [tx(MON, 130)], WED)
        self.assertEqual([i.reference for i in found], [Decimal("40.00")])

    def test_sporadic_category_has_no_normal(self):
        found = week_insights(self.history(weeks=2) + [tx(MON, 300)], WED)
        self.assertEqual(found, [])

    def test_income_and_ignored_do_not_count(self):
        current = [tx(MON, 300, flow="INCOME"), tx(MON, 300, review="IGNORED")]
        self.assertEqual(week_insights(self.history() + current, WED), [])


class AlertTest(unittest.TestCase):
    def test_each_alert_goes_once_per_period(self):
        found = month_insights(trends([row("Mercado", 480, 200)]))
        self.assertEqual(len(new_alerts(found, set())), 1)
        self.assertEqual(new_alerts(found, {found[0].key}), [])

    def test_alert_text_uses_only_computed_numbers(self):
        found = month_insights(trends([row("Mercado", 480, 270)]))
        self.assertEqual(
            alert_text(found[0]),
            "Mercado: R$ 480,00 neste mês, R$ 210,00 acima da sua média no mesmo período (+78%).",
        )

    def test_brl(self):
        self.assertEqual(brl(Decimal("1234567.5")), "R$ 1.234.567,50")
        self.assertEqual(brl(Decimal("0.1")), "R$ 0,10")


if __name__ == "__main__":
    unittest.main()
