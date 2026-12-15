import subprocess
import unittest

from nasagent.pc import CommandPc, PcNotConfigured


class FakeRunner:
    def __init__(self, returncode=0, stdout="", raises=None):
        self.returncode, self.stdout, self.raises = returncode, stdout, raises
        self.calls = []

    def __call__(self, args, **kw):
        self.calls.append(args)
        if self.raises:
            raise self.raises
        return subprocess.CompletedProcess(args, self.returncode, self.stdout, "")


class CommandPcTest(unittest.TestCase):
    def test_commands_run_without_shell(self):
        run = FakeRunner()
        CommandPc(wake_command="wakeonlan 'AA:BB:CC:DD:EE:FF'", runner=run).wake()
        self.assertEqual(run.calls[0], ["wakeonlan", "AA:BB:CC:DD:EE:FF"])

    def test_missing_commands(self):
        pc = CommandPc()
        self.assertFalse(pc.can_wake)
        with self.assertRaises(PcNotConfigured):
            pc.wake()
        with self.assertRaises(PcNotConfigured):
            pc.shutdown()

    def test_status_parses_json(self):
        run = FakeRunner(stdout='{"user_session_active": false, "gpu_busy": true}')
        status = CommandPc(status_command="ssh pc status", runner=run).status()
        self.assertTrue(status.known)
        self.assertFalse(status.user_session_active)
        self.assertTrue(status.gpu_busy)

    def test_status_unknown_never_allows_shutdown(self):
        for runner in (FakeRunner(stdout="lixo"), FakeRunner(returncode=255),
                       FakeRunner(raises=subprocess.TimeoutExpired("ssh", 30))):
            status = CommandPc(status_command="ssh pc status", runner=runner).status()
            self.assertFalse(status.known)
            self.assertTrue(status.user_session_active)
        self.assertTrue(CommandPc().status().user_session_active)

    def test_failed_wake_raises(self):
        with self.assertRaises(RuntimeError):
            CommandPc(wake_command="wakeonlan x", runner=FakeRunner(returncode=1)).wake()


if __name__ == "__main__":
    unittest.main()
