import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from nasagent.power import IDLE_BEFORE_SHUTDOWN, Action, PcState, after_job, can_load_model, on_new_job

NOW = datetime(2026, 12, 15, 13, 0, tzinfo=timezone.utc)
IDLE = NOW - IDLE_BEFORE_SHUTDOWN - timedelta(seconds=1)

WOKEN = PcState(
    online=True,
    woken_by_agent=True,
    user_session_active=False,
    gpu_busy=False,
    queue_empty=True,
    last_job_finished_at=IDLE,
)


class WakeTest(unittest.TestCase):
    def test_offline_pc_is_woken(self):
        self.assertEqual(on_new_job(replace(WOKEN, online=False)), Action.WAKE)

    def test_online_pc_is_left_alone(self):
        self.assertEqual(on_new_job(WOKEN), Action.NOTHING)

    def test_busy_gpu_keeps_the_model_out(self):
        self.assertFalse(can_load_model(replace(WOKEN, gpu_busy=True)))
        self.assertTrue(can_load_model(WOKEN))


class ShutdownTest(unittest.TestCase):
    def test_pc_the_agent_woke_is_shut_down_after_idle(self):
        self.assertEqual(after_job(WOKEN, NOW), Action.SHUTDOWN)

    def test_waits_for_a_follow_up_message(self):
        recent = replace(WOKEN, last_job_finished_at=NOW - timedelta(minutes=2))
        self.assertEqual(after_job(recent, NOW), Action.NOTHING)

    def test_pending_queue_keeps_it_on(self):
        self.assertEqual(after_job(replace(WOKEN, queue_empty=False), NOW), Action.NOTHING)

    def test_never_shuts_down_a_pc_the_user_turned_on(self):
        self.assertEqual(after_job(replace(WOKEN, woken_by_agent=False), NOW), Action.UNLOAD_MODEL)

    def test_never_shuts_down_when_the_user_logged_in(self):
        self.assertEqual(after_job(replace(WOKEN, user_session_active=True), NOW), Action.UNLOAD_MODEL)


if __name__ == "__main__":
    unittest.main()
