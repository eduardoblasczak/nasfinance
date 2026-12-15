import json
import unittest
from datetime import datetime, timezone
from decimal import Decimal

from nasagent.fastpath import EXPENSE, INCOME, NEEDS_ACCOUNT, Options, Proposal, Unresolved
from nasagent.llm import OllamaClient, OllamaError, Question, validate
from nasagent.web import TransportError

from .fakes import FakeTransport

OPTIONS = Options(
    accounts=("Nubank", "Vale Refeicao"),
    expense_categories=("Mercado", "Delivery"),
    income_categories=("Salario",),
)
SENT = datetime(2026, 12, 16, 2, 30, tzinfo=timezone.utc)  # 23:30 do dia 15 em Sao Paulo


def answer(**kw):
    base = {"intent": "lancamento", "flow": EXPENSE, "amount": 50, "category": None, "account": None}
    base.update(kw)
    return base


class ValidateTest(unittest.TestCase):
    def test_good_entry(self):
        p = validate(answer(amount=42.5, category="delivery", account="nubank"),
                     "pedi um lanche de quarenta e dois e cinquenta, 42,50 no nubank", SENT, OPTIONS)
        self.assertIsInstance(p, Proposal)
        self.assertEqual((p.amount, p.category, p.account), (Decimal("42.50"), "Delivery", "Nubank"))
        self.assertEqual(p.occurred_on.isoformat(), "2026-12-15")

    def test_number_guard(self):
        r = validate(answer(amount=60, account="Nubank"), "gastei 50 no mercado", SENT, OPTIONS)
        self.assertEqual(r.reason, "valor nao confere com a mensagem")
        r = validate(answer(amount=None), "gastei cinquenta", SENT, OPTIONS)
        self.assertIsInstance(r, Unresolved)

    def test_invented_names_rejected(self):
        r = validate(answer(category="Farmacia", account="Nubank"), "50 na farmacia", SENT, OPTIONS)
        self.assertTrue(r.reason.startswith("categoria fora da lista"))
        r = validate(answer(account="Itau"), "50 no itau", SENT, OPTIONS)
        self.assertTrue(r.reason.startswith("conta fora da lista"))

    def test_income_uses_income_categories(self):
        r = validate(answer(flow=INCOME, category="Mercado", account="Nubank"), "entrou 50", SENT, OPTIONS)
        self.assertIsInstance(r, Unresolved)
        p = validate(answer(flow=INCOME, category="Salario", account="Nubank"), "entrou 50", SENT, OPTIONS)
        self.assertEqual(p.flow, INCOME)

    def test_missing_account(self):
        r = validate(answer(category="Mercado"), "50 mercado", SENT, OPTIONS)
        self.assertEqual(r.reason, NEEDS_ACCOUNT)
        self.assertEqual(r.partial.category, "Mercado")
        p = validate(answer(category="Mercado"), "50 mercado", SENT, OPTIONS, default_account="Nubank")
        self.assertEqual(p.account, "Nubank")

    def test_question_and_other(self):
        self.assertIsInstance(validate(answer(intent="pergunta"), "quanto gastei?", SENT, OPTIONS), Question)
        self.assertIsInstance(validate(answer(intent="outro"), "bom dia", SENT, OPTIONS), Unresolved)
        self.assertIsInstance(validate("lixo", "x", SENT, OPTIONS), Unresolved)


class ClientTest(unittest.TestCase):
    def test_interpret_sends_fixed_format_and_no_thinking(self):
        content = json.dumps(answer(category="Mercado", account="Nubank"))
        t = FakeTransport((200, {"message": {"content": content}}))
        p = OllamaClient("http://pc.invalid:11434", "qwen3.5:9b", t).interpret("50 mercado nubank", SENT, OPTIONS)
        self.assertIsInstance(p, Proposal)
        sent = t.calls[0]["json"]
        self.assertEqual(sent["model"], "qwen3.5:9b")
        self.assertFalse(sent["think"])
        self.assertEqual(sent["options"]["temperature"], 0)
        self.assertEqual(sent["format"]["required"][0], "intent")
        self.assertIn("Nubank", sent["messages"][0]["content"])
        self.assertGreater(t.calls[0]["timeout"], 130)

    def test_bad_content_is_an_error_to_retry(self):
        t = FakeTransport((200, {"message": {"content": "nao e json"}}))
        with self.assertRaises(OllamaError):
            OllamaClient("http://pc.invalid", "qwen3.5:9b", t).interpret("50", SENT, OPTIONS)

    def test_is_up(self):
        self.assertTrue(OllamaClient("http://pc", "m", FakeTransport((200, {"version": "x"}))).is_up())
        self.assertFalse(OllamaClient("http://pc", "m", FakeTransport((0, TransportError("x")))).is_up())

    def test_unload(self):
        t = FakeTransport((200, {}))
        OllamaClient("http://pc", "qwen3.5:9b", t).unload()
        self.assertEqual(t.calls[0]["json"], {"model": "qwen3.5:9b", "keep_alive": 0})


if __name__ == "__main__":
    unittest.main()
