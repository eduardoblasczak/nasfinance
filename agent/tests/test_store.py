import unittest
from datetime import datetime, timedelta, timezone

from nasagent.store import MAX_ATTEMPTS, Store

NOW = datetime(2026, 12, 15, 15, 0, tzinfo=timezone(timedelta(hours=-3)))


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")

    def tearDown(self):
        self.store.close()

    def test_offset_starts_at_zero_and_persists(self):
        self.assertEqual(self.store.telegram_offset(), 0)
        self.store.set_telegram_offset(42)
        self.assertEqual(self.store.telegram_offset(), 42)

    def test_queue_keeps_order_and_time(self):
        self.assertTrue(self.store.queue_empty())
        a = self.store.enqueue(1, "primeira", NOW)
        self.store.enqueue(1, "segunda", NOW + timedelta(minutes=1))
        jobs = self.store.pending_jobs()
        self.assertEqual([j.text for j in jobs], ["primeira", "segunda"])
        self.assertEqual(jobs[0].sent_at, NOW)
        self.store.finish_job(a)
        self.assertEqual([j.text for j in self.store.pending_jobs()], ["segunda"])

    def test_job_gives_up_after_max_attempts(self):
        job = self.store.enqueue(1, "texto", NOW)
        for _ in range(MAX_ATTEMPTS - 1):
            self.assertFalse(self.store.fail_attempt(job))
        self.assertTrue(self.store.fail_attempt(job))
        self.assertTrue(self.store.queue_empty())

    def test_choice_is_taken_once_and_only_by_its_chat(self):
        token = self.store.save_choice(7, {"amount": "50.00"}, NOW)
        self.assertLessEqual(len(token), 8)
        self.assertIsNone(self.store.take_choice(token, 8))
        self.assertEqual(self.store.take_choice(token, 7), {"amount": "50.00"})
        self.assertIsNone(self.store.take_choice(token, 7))

    def test_alert_keys_roundtrip(self):
        key = ("month", "Mercado", "2026-12")
        self.store.mark_alert_sent(key, NOW)
        self.store.mark_alert_sent(key, NOW)
        self.assertEqual(self.store.sent_alert_keys(), {key})

    def test_kv_delete_with_none(self):
        self.store.put("woken_by_agent", "1")
        self.store.put("woken_by_agent", None)
        self.assertIsNone(self.store.get("woken_by_agent"))


if __name__ == "__main__":
    unittest.main()
