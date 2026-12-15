import unittest

from nasagent.config import ConfigError, load

# Valores ficticios: nenhum token real passa por aqui.
BASE = {
    "TELEGRAM_BOT_TOKEN": "123:fake",
    "TELEGRAM_ALLOWED_USER_IDS": "111, 222",
    "NASFINANCE_URL": "https://exemplo.invalid/",
    "SHORTCUT_TOKEN": "fake-shortcut",
    "OLLAMA_URL": "http://pc.invalid:11434",
}


class LoadTest(unittest.TestCase):
    def test_minimal(self):
        cfg = load(BASE)
        self.assertEqual(cfg.allowed_user_ids, frozenset({111, 222}))
        self.assertEqual(cfg.nasfinance_url, "https://exemplo.invalid")
        self.assertEqual(cfg.ollama_model, "qwen3.5:9b")
        self.assertIsNone(cfg.default_account)
        self.assertIsNone(cfg.pc_wake_command)

    def test_missing_lists_every_name(self):
        with self.assertRaises(ConfigError) as ctx:
            load({"TELEGRAM_BOT_TOKEN": "x"})
        for name in ("TELEGRAM_ALLOWED_USER_IDS", "NASFINANCE_URL", "SHORTCUT_TOKEN", "OLLAMA_URL"):
            self.assertIn(name, str(ctx.exception))

    def test_blank_counts_as_missing(self):
        with self.assertRaises(ConfigError):
            load({**BASE, "SHORTCUT_TOKEN": "   "})

    def test_bad_user_ids(self):
        with self.assertRaises(ConfigError):
            load({**BASE, "TELEGRAM_ALLOWED_USER_IDS": "eduardo"})

    def test_cloud_model_rejected(self):
        with self.assertRaises(ConfigError):
            load({**BASE, "OLLAMA_MODEL": "qwen3.5:9b:cloud"})
        with self.assertRaises(ConfigError):
            load({**BASE, "OLLAMA_MODEL": "llama3:70b"})

    def test_access_pair(self):
        with self.assertRaises(ConfigError):
            load({**BASE, "CF_ACCESS_CLIENT_ID": "id"})
        cfg = load({**BASE, "CF_ACCESS_CLIENT_ID": "id", "CF_ACCESS_CLIENT_SECRET": "s"})
        self.assertEqual(cfg.cf_access_client_id, "id")

    def test_repr_hides_secrets(self):
        cfg = load(BASE)
        self.assertNotIn("fake", repr(cfg))


if __name__ == "__main__":
    unittest.main()
