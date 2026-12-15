import unittest
from decimal import Decimal

from nasagent.nasfinance import NasFinanceClient, NasFinanceError
from nasagent.telegram import TelegramClient, TelegramError

from .fakes import FakeTransport


class TelegramClientTest(unittest.TestCase):
    def test_send_with_buttons(self):
        t = FakeTransport((200, {"ok": True, "result": {"message_id": 9}}))
        msg = TelegramClient("123:fake", t).send_message(5, "oi", [[("Desfazer", "undo:1")]])
        self.assertEqual(msg["message_id"], 9)
        self.assertTrue(t.calls[0]["url"].endswith("/sendMessage"))
        self.assertEqual(t.calls[0]["json"]["reply_markup"],
                         {"inline_keyboard": [[{"text": "Desfazer", "callback_data": "undo:1"}]]})

    def test_long_polling_timeout_is_longer_on_http(self):
        t = FakeTransport((200, {"ok": True, "result": []}))
        TelegramClient("123:fake", t).get_updates(10, timeout=50)
        self.assertEqual(t.calls[0]["json"]["offset"], 10)
        self.assertGreater(t.calls[0]["timeout"], 50)

    def test_error_never_carries_the_token(self):
        t = FakeTransport((401, {"ok": False, "description": "Unauthorized"}))
        with self.assertRaises(TelegramError) as ctx:
            TelegramClient("123:fake", t).send_message(5, "oi")
        self.assertNotIn("fake", str(ctx.exception))


class NasFinanceClientTest(unittest.TestCase):
    def client(self, *responses, **kw):
        self.t = FakeTransport(*responses)
        return NasFinanceClient("https://exemplo.invalid/", "tok", transport=self.t, **kw)

    def test_headers_with_access(self):
        c = self.client((200, {"accounts": [], "expenseCategories": [], "incomeCategories": []}),
                        cf_client_id="id", cf_client_secret="sec")
        c.options()
        h = self.t.calls[0]["headers"]
        self.assertEqual(h["Authorization"], "Bearer tok")
        self.assertEqual(h["CF-Access-Client-Id"], "id")
        self.assertEqual(self.t.calls[0]["url"], "https://exemplo.invalid/api/v1/quick-entry/options")

    def test_options(self):
        c = self.client((200, {"accounts": ["Nubank"], "expenseCategories": ["Mercado"],
                               "incomeCategories": ["Salario"]}))
        opts = c.options()
        self.assertEqual(opts.accounts, ("Nubank",))
        self.assertEqual(opts.income_categories, ("Salario",))

    def test_quick_entry(self):
        c = self.client((201, {"id": 77, "amount": 50.0, "flow": "EXPENSE", "accountName": "Nubank",
                               "categoryName": "Mercado", "occurredOn": "2026-12-15"}))
        entry = c.quick_entry({"amount": "50.00", "account": "Nubank"})
        self.assertEqual(entry.id, 77)
        self.assertEqual(entry.amount, Decimal("50.0"))
        self.assertEqual(self.t.calls[0]["method"], "POST")

    def test_422_keeps_details(self):
        c = self.client((422, {"status": 422, "message": "Conta nao encontrada", "details": ["Nubank"]}))
        with self.assertRaises(NasFinanceError) as ctx:
            c.quick_entry({"amount": "1.00", "account": "X"})
        self.assertEqual(ctx.exception.status, 422)
        self.assertEqual(ctx.exception.details, ["Nubank"])

    def test_undo(self):
        c = self.client((204, None))
        c.undo(77)
        self.assertEqual(self.t.calls[0]["method"], "DELETE")
        self.assertTrue(self.t.calls[0]["url"].endswith("/api/v1/quick-entry/77"))

    def test_undo_too_old(self):
        c = self.client((409, {"message": "mais de 24 horas"}))
        with self.assertRaises(NasFinanceError) as ctx:
            c.undo(77)
        self.assertEqual(ctx.exception.status, 409)


if __name__ == "__main__":
    unittest.main()
