"""O bot de ponta a ponta, com Telegram, nasFinance, Ollama e PC falsos."""

import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from nasagent import power
from nasagent.bot import (CANT_WAKE, GPU_BUSY, QUESTIONS_LATER, QUEUED, WAKE_FAILED, WAKING, Bot,
                          confirmation)
from nasagent.fastpath import EXPENSE, NEEDS_ACCOUNT, Options, Proposal, Unresolved
from nasagent.llm import OllamaError, Question
from nasagent.nasfinance import Entry, NasFinanceError
from nasagent.pc import PcStatus
from nasagent.store import MAX_ATTEMPTS, Store

OWNER = 111
CHAT = 500
OPTIONS = Options(accounts=("Nubank", "Vale Refeicao", "Conta Corrente"),
                  expense_categories=("Mercado", "Delivery"), income_categories=("Salario",))
# 15/12/2026 23:50 em Sao Paulo = 16/12 02:50 UTC.
SENT = datetime(2026, 12, 16, 2, 50, tzinfo=timezone.utc)


class FakeTelegram:
    def __init__(self):
        self.sent, self.edits, self.answers = [], [], []

    def send_message(self, chat_id, text, buttons=None):
        self.sent.append((chat_id, text, buttons))
        return {"message_id": len(self.sent)}

    def edit_message(self, chat_id, message_id, text, buttons=None):
        self.edits.append((chat_id, message_id, text, buttons))

    def answer_callback(self, callback_id, text=None):
        self.answers.append((callback_id, text))


class FakeNasFinance:
    def __init__(self):
        self.posted, self.undone = [], []
        self.fail_post = None
        self.fail_undo = None

    def options(self):
        return OPTIONS

    def quick_entry(self, body):
        if self.fail_post:
            raise self.fail_post
        self.posted.append(body)
        return Entry(id=len(self.posted), amount=Decimal(body["amount"]), flow=body["flow"],
                     account=body["account"], category=body.get("category"), occurred_on=body["occurredOn"])

    def undo(self, entry_id):
        if self.fail_undo:
            raise self.fail_undo
        self.undone.append(entry_id)


class FakeOllama:
    def __init__(self, up=False):
        self.up = up
        self.results = []
        self.calls = []
        self.unloads = 0

    def is_up(self):
        return self.up

    def interpret(self, text, sent_at, options, *, default_account=None):
        self.calls.append((text, sent_at))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def unload(self):
        self.unloads += 1


class FakePc:
    def __init__(self, can_wake=True):
        self.can_wake = can_wake
        self.can_shutdown = True
        self.wakes = self.shutdowns = 0
        self.state = PcStatus(user_session_active=False, gpu_busy=False)

    def wake(self):
        self.wakes += 1

    def status(self):
        return self.state

    def shutdown(self):
        self.shutdowns += 1


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def message(text, user=OWNER, sent=SENT):
    return {"update_id": 1, "message": {"message_id": 1, "from": {"id": user}, "chat": {"id": CHAT},
                                        "date": int(sent.timestamp()), "text": text}}


def press(data, user=OWNER, message_id=77):
    return {"update_id": 2, "callback_query": {"id": "cb", "from": {"id": user}, "data": data,
                                               "message": {"message_id": message_id, "chat": {"id": CHAT}}}}


def proposal(account="Nubank", amount="50.00"):
    return Proposal(amount=Decimal(amount), flow=EXPENSE, account=account, category="Mercado",
                    occurred_on=date(2026, 12, 15), description="x")


class BotTest(unittest.TestCase):
    def setUp(self):
        self.tg, self.nf, self.ollama, self.pc = FakeTelegram(), FakeNasFinance(), FakeOllama(), FakePc()
        self.store = Store(":memory:")
        self.clock = Clock(SENT + timedelta(minutes=1))
        self.bot = Bot(self.tg, self.nf, self.ollama, self.pc, self.store,
                       allowed_user_ids={OWNER}, clock=self.clock)

    def tearDown(self):
        self.store.close()

    # ---- caminho rapido --------------------------------------------
    def test_simple_message_posts_with_undo_and_message_date(self):
        self.bot.handle_update(message("gastei 50 no mercado nubank"))
        self.assertEqual(self.nf.posted[0]["occurredOn"], "2026-12-15")
        chat, text, buttons = self.tg.sent[-1]
        self.assertEqual(text, "Lançado: R$ 50,00 em Mercado, conta Nubank, dia 15/12.")
        self.assertEqual(buttons, [[("Desfazer", "undo:1")]])
        self.assertEqual(self.pc.wakes, 0)

    def test_strangers_are_ignored_silently(self):
        self.bot.handle_update(message("gastei 50 no mercado nubank", user=999))
        self.bot.handle_update(press("undo:1", user=999))
        self.assertEqual((self.nf.posted, self.nf.undone, self.tg.sent), ([], [], []))

    def test_server_refusal_is_reported(self):
        self.nf.fail_post = NasFinanceError(422, "Conta nao encontrada")
        self.bot.handle_update(message("gastei 50 no mercado nubank"))
        self.assertIn("recusou", self.tg.sent[-1][1])

    def test_audio_and_commands(self):
        self.bot.handle_update({"message": {"from": {"id": OWNER}, "chat": {"id": CHAT}, "date": 0, "voice": {}}})
        self.assertIn("Áudio", self.tg.sent[-1][1])
        self.bot.handle_update(message("/start"))
        self.assertIn("gastei 50", self.tg.sent[-1][1])

    # ---- conta com botoes ------------------------------------------
    def test_missing_account_asks_with_buttons_and_posts_on_press(self):
        self.bot.handle_update(message("gastei 50 no mercado"))
        self.assertEqual(self.nf.posted, [])
        _, text, buttons = self.tg.sent[-1]
        self.assertEqual(text, "Qual conta? R$ 50,00 em Mercado")
        labels = [label for row in buttons for label, _ in row]
        self.assertEqual(labels, ["Nubank", "Vale Refeicao", "Conta Corrente", "Cancelar"])
        data = buttons[0][1][1]  # Vale Refeicao
        self.assertLessEqual(len(data.encode()), 64)

        self.bot.handle_update(press(data))
        self.assertEqual(self.nf.posted[0]["account"], "Vale Refeicao")
        self.assertEqual(self.nf.posted[0]["occurredOn"], "2026-12-15")
        self.assertIn("conta Vale Refeicao", self.tg.edits[-1][2])

        # Segundo toque no mesmo botao nao lanca de novo.
        self.bot.handle_update(press(data))
        self.assertEqual(len(self.nf.posted), 1)
        self.assertEqual(self.tg.answers[-1][1], "Essa pergunta já foi respondida.")

    def test_cancel(self):
        self.bot.handle_update(message("gastei 50 no mercado"))
        cancel = self.tg.sent[-1][2][-1][0][1]
        self.bot.handle_update(press(cancel))
        self.assertIn("Cancelado", self.tg.edits[-1][2])
        self.assertEqual(self.nf.posted, [])

    # ---- desfazer --------------------------------------------------
    def test_undo(self):
        self.bot.handle_update(press("undo:7"))
        self.assertEqual(self.nf.undone, [7])
        self.assertIn("Desfeito", self.tg.edits[-1][2])

    def test_undo_too_old(self):
        self.nf.fail_undo = NasFinanceError(409, "velho")
        self.bot.handle_update(press("undo:7"))
        self.assertIn("24 horas", self.tg.answers[-1][1])
        self.assertEqual(self.tg.edits, [])

    # ---- fila da IA e PC -------------------------------------------
    def test_hard_message_wakes_the_pc_once(self):
        self.bot.handle_update(message("paguei o almoço de ontem, 30 e mais 12 de gorjeta"))
        self.assertEqual([t for _, t, _ in self.tg.sent], [QUEUED, WAKING])
        self.assertEqual(self.pc.wakes, 1)
        self.bot.handle_update(message("outra 10 e 20"))
        self.assertEqual(self.pc.wakes, 1)
        self.assertEqual(len(self.store.pending_jobs()), 2)

    def test_cannot_wake(self):
        self.pc.can_wake = False
        self.bot.handle_update(message("30 e 12"))
        self.assertEqual(self.tg.sent[-1][1], CANT_WAKE)

    def test_pc_already_on_is_not_marked_as_woken(self):
        self.ollama.up = True
        self.bot.handle_update(message("30 e 12"))
        self.assertEqual(self.pc.wakes, 0)
        self.assertIsNone(self.store.get("woken_by_agent"))

    def test_queue_drains_when_the_pc_answers_and_keeps_the_sent_date(self):
        self.bot.handle_update(message("30 e 12"))
        self.clock.now = SENT + timedelta(hours=8)  # processada no dia seguinte
        self.ollama.up = True
        self.ollama.results = [proposal(amount="42.00")]
        self.bot.tick()
        self.assertEqual(self.ollama.calls[0][1], SENT)
        self.assertEqual(self.nf.posted[0]["amount"], "42.00")
        self.assertTrue(self.store.queue_empty())

    def test_model_answers_other_than_entries(self):
        self.ollama.up = True
        for text in ("quanto gastei?", "bom dia 1 2", "30 e 12"):
            self.bot.handle_update(message(text))
        self.ollama.results = [Question("quanto gastei?"), Unresolved("nao entendi como lancamento"),
                               Unresolved(NEEDS_ACCOUNT, partial=proposal(account=None))]
        self.bot.tick()
        texts = [t for _, t, _ in self.tg.sent]
        self.assertIn(QUESTIONS_LATER, texts)
        self.assertTrue(any(t.startswith("Não lancei") for t in texts))
        self.assertTrue(texts[-1].startswith("Qual conta?"))
        self.assertEqual(self.nf.posted, [])

    def test_failures_retry_then_give_up(self):
        self.ollama.up = True
        self.bot.handle_update(message("30 e 12"))
        self.ollama.results = [OllamaError("x")] * MAX_ATTEMPTS
        for _ in range(MAX_ATTEMPTS):
            self.bot.tick()
        self.assertTrue(self.store.queue_empty())
        self.assertTrue(self.tg.sent[-1][1].startswith("Não consegui processar"))

    def test_busy_gpu_waits_and_warns_once(self):
        self.ollama.up = True
        self.pc.state = PcStatus(user_session_active=True, gpu_busy=True)
        self.bot.handle_update(message("30 e 12"))
        self.bot.tick()
        self.bot.tick()
        self.assertEqual([t for _, t, _ in self.tg.sent].count(GPU_BUSY), 1)
        self.assertEqual(self.ollama.calls, [])

    def test_wake_timeout_is_reported(self):
        self.bot.handle_update(message("30 e 12"))
        self.clock.now += power.WAKE_TIMEOUT + timedelta(seconds=1)
        self.bot.tick()
        self.assertEqual(self.tg.sent[-1][1], WAKE_FAILED)

    def test_shuts_down_only_a_pc_it_woke_after_idle(self):
        self.bot.handle_update(message("30 e 12"))
        self.ollama.up = True
        self.ollama.results = [proposal()]
        self.bot.tick()
        self.bot.tick()
        self.assertEqual(self.pc.shutdowns, 0)  # ainda dentro dos 10 minutos
        self.clock.now += power.IDLE_BEFORE_SHUTDOWN + timedelta(seconds=1)
        self.bot.tick()
        self.assertEqual(self.pc.shutdowns, 1)
        self.assertIsNone(self.store.get("woken_by_agent"))

    def test_user_logged_in_only_unloads_the_model(self):
        self.bot.handle_update(message("30 e 12"))
        self.ollama.up = True
        self.ollama.results = [proposal()]
        self.pc.state = PcStatus(user_session_active=True, gpu_busy=False)
        self.bot.tick()
        self.clock.now += power.IDLE_BEFORE_SHUTDOWN + timedelta(seconds=1)
        self.bot.tick()
        self.bot.tick()
        self.assertEqual((self.pc.shutdowns, self.ollama.unloads), (0, 1))


class ConfirmationTest(unittest.TestCase):
    def test_income(self):
        e = Entry(id=1, amount=Decimal("1500"), flow="INCOME", account="Conta Corrente",
                  category="Salario", occurred_on="2026-12-05")
        self.assertEqual(confirmation(e), "Entrada: R$ 1.500,00 em Salario, conta Conta Corrente, dia 05/12.")


if __name__ == "__main__":
    unittest.main()
