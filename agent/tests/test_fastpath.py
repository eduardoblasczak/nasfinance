import unittest
from datetime import date, datetime, timezone
from decimal import Decimal

from nasagent.fastpath import EXPENSE, INCOME, Options, Proposal, Unresolved, amounts_in, resolve

# Nomes ficticios, no formato de GET /api/v1/quick-entry/options.
OPTIONS = Options(
    accounts=("Nubank", "Vale Refeicao", "Conta Corrente"),
    expense_categories=("Mercado", "Transporte", "Delivery", "Mercado Livre"),
    income_categories=("Salario", "Reembolsos"),
)

# 15/12/2026 13:00 UTC = 10:00 em Sao Paulo.
NOON = datetime(2026, 12, 15, 13, 0, tzinfo=timezone.utc)


def ok(text, **kw) -> Proposal:
    result = resolve(text, NOON, OPTIONS, **kw)
    assert isinstance(result, Proposal), result
    return result


def why(text, **kw) -> str:
    result = resolve(text, NOON, OPTIONS, **kw)
    assert isinstance(result, Unresolved), result
    return result.reason


class AmountTest(unittest.TestCase):
    def test_brazilian_formats(self):
        for text, expected in [
            ("gastei 50 no mercado nubank", "50.00"),
            ("gastei 50,9 no mercado nubank", "50.90"),
            ("gastei R$ 1.234,56 no mercado nubank", "1234.56"),
            ("gastei R$50 no mercado nubank", "50.00"),
            ("gastei 50.90 no mercado nubank", "50.90"),
            ("gastei 1.200 no mercado nubank", "1200.00"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(ok(text).amount, Decimal(expected))

    def test_no_amount_or_two_numbers_go_to_the_model(self):
        self.assertEqual(why("gastei cinquenta no mercado nubank"), "nenhum valor na mensagem")
        self.assertEqual(why("dia 12 gastei 50 no mercado nubank"), "mais de um numero na mensagem")

    def test_ambiguous_format_is_not_guessed(self):
        self.assertEqual(why("gastei 1.23.4 no mercado nubank"), "valor em formato que nao reconheco")
        self.assertEqual(why("gastei 50,999 no mercado nubank"), "valor em formato que nao reconheco")


class MatchTest(unittest.TestCase):
    def test_category_and_account_by_whole_word_without_accent(self):
        entry = ok("Gastei 32,90 no delivery no NUBANK")
        self.assertEqual((entry.category, entry.account, entry.flow), ("Delivery", "Nubank", EXPENSE))
        self.assertEqual(ok("12 transporte vale refeição").account, "Vale Refeicao")

    def test_two_categories_is_ambiguous(self):
        # "mercado livre" contem "mercado": casar os dois seria adivinhar.
        self.assertTrue(why("50 mercado livre nubank").startswith("mais de uma categoria possivel"))

    def test_category_is_optional_account_is_not(self):
        self.assertIsNone(ok("gastei 50 nubank").category)
        self.assertEqual(why("gastei 50 no mercado"), "conta nao informada")
        self.assertEqual(ok("gastei 50 no mercado", default_account="Nubank").account, "Nubank")

    def test_missing_account_keeps_the_rest_for_the_buttons(self):
        partial = resolve("gastei 50 no mercado", NOON, OPTIONS).partial
        self.assertEqual((partial.amount, partial.category, partial.account), (Decimal("50.00"), "Mercado", None))
        self.assertIsNone(resolve("50 e 30 nubank", NOON, OPTIONS).partial)

    def test_amounts_in_lists_every_number(self):
        self.assertEqual(amounts_in("paguei 1.234,56 e 30"), [Decimal("1234.56"), Decimal("30")])

    def test_income_words_switch_flow_and_category_list(self):
        entry = ok("recebi 1.500 de salário na conta corrente")
        self.assertEqual((entry.flow, entry.category, entry.account), (INCOME, "Salario", "Conta Corrente"))


class DateTest(unittest.TestCase):
    def test_date_is_when_the_message_was_sent_in_sao_paulo(self):
        # 23:50 em Sao Paulo ja e o dia seguinte em UTC; processada de manha, continua no dia 15.
        late = datetime(2026, 12, 16, 2, 50, tzinfo=timezone.utc)
        self.assertEqual(resolve("50 mercado nubank", late, OPTIONS).occurred_on, date(2026, 12, 15))

    def test_naive_datetime_is_rejected(self):
        with self.assertRaises(ValueError):
            resolve("50 mercado nubank", datetime(2026, 12, 15, 10, 0), OPTIONS)


class BodyTest(unittest.TestCase):
    def test_quick_entry_body(self):
        self.assertEqual(
            ok("gastei 50 no mercado nubank").to_quick_entry(),
            {
                "amount": "50.00",
                "flow": "EXPENSE",
                "account": "Nubank",
                "category": "Mercado",
                "occurredOn": "2026-12-15",
                "description": "gastei 50 no mercado nubank",
            },
        )


if __name__ == "__main__":
    unittest.main()
