import unittest
from datetime import datetime, timezone

from nasagent.__main__ import POLL_BUSY, POLL_IDLE, main, run_once
from nasagent.store import Store


class FakeTg:
    def __init__(self, updates):
        self.updates = updates
        self.timeouts = []

    def get_updates(self, offset, timeout):
        self.timeouts.append((offset, timeout))
        return self.updates


class FakeBot:
    def __init__(self, tg, explode_on=None):
        self.tg = tg
        self.handled = []
        self.ticks = 0
        self.explode_on = explode_on

    def handle_update(self, update):
        if update["update_id"] == self.explode_on:
            raise ValueError("mensagem estranha")
        self.handled.append(update["update_id"])

    def tick(self):
        self.ticks += 1


class RunOnceTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")

    def tearDown(self):
        self.store.close()

    def test_offset_advances_even_when_an_update_fails(self):
        bot = FakeBot(FakeTg([{"update_id": 5}, {"update_id": 6}, {"update_id": 7}]), explode_on=6)
        with self.assertLogs("nasagent", level="ERROR"):
            run_once(bot, self.store)
        self.assertEqual(bot.handled, [5, 7])
        self.assertEqual(self.store.telegram_offset(), 8)
        self.assertEqual(bot.ticks, 1)

    def test_polls_faster_with_work_pending(self):
        bot = FakeBot(FakeTg([]))
        run_once(bot, self.store)
        self.store.enqueue(1, "x", datetime.now(timezone.utc))
        run_once(bot, self.store)
        self.assertEqual([t for _, t in bot.tg.timeouts], [POLL_IDLE, POLL_BUSY])


class MainTest(unittest.TestCase):
    def test_missing_config_exits_with_message(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch("sys.stderr") as err:
            self.assertEqual(main(), 2)
        self.assertIn("TELEGRAM_BOT_TOKEN", "".join(c.args[0] for c in err.write.call_args_list))


if __name__ == "__main__":
    unittest.main()
