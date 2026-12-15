"""Estado do bot em SQLite, no proprio servidor.

O bot pode reiniciar a qualquer momento (queda de energia, atualizacao), e o
PC leva minutos para ligar. Guardar aqui o offset do Telegram, a fila da IA e
as perguntas em aberto evita lancar duas vezes a mesma mensagem ou perder uma
que chegou enquanto o PC ligava.
"""

import json
import secrets
import sqlite3
from datetime import datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id    INTEGER NOT NULL,
    text       TEXT NOT NULL,
    sent_at    TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'pending',
    attempts   INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS choices (
    token      TEXT PRIMARY KEY,
    chat_id    INTEGER NOT NULL,
    payload    TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sent_alerts (
    key     TEXT PRIMARY KEY,
    sent_at TEXT NOT NULL
);
"""

# Depois de tantas tentativas a mensagem volta para o usuario, para nao
# acordar o PC em loop por causa de uma mensagem que o modelo nao entende.
MAX_ATTEMPTS = 3


class Store:
    def __init__(self, path):
        self._db = sqlite3.connect(path)
        self._db.executescript(SCHEMA)
        self._db.commit()

    def close(self):
        self._db.close()

    # ---- chave/valor -------------------------------------------------
    def get(self, key, default=None):
        row = self._db.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return default if row is None else row[0]

    def put(self, key, value):
        with self._db:
            if value is None:
                self._db.execute("DELETE FROM kv WHERE key = ?", (key,))
            else:
                self._db.execute("INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)", (key, str(value)))

    def telegram_offset(self):
        return int(self.get("telegram_offset", "0"))

    def set_telegram_offset(self, offset):
        self.put("telegram_offset", offset)

    # ---- fila da IA --------------------------------------------------
    def enqueue(self, chat_id, text, sent_at):
        with self._db:
            cur = self._db.execute(
                "INSERT INTO jobs (chat_id, text, sent_at) VALUES (?, ?, ?)",
                (chat_id, text, sent_at.isoformat()))
        return cur.lastrowid

    def pending_jobs(self):
        rows = self._db.execute(
            "SELECT id, chat_id, text, sent_at, attempts FROM jobs WHERE status = 'pending' ORDER BY id").fetchall()
        return [Job(r[0], r[1], r[2], datetime.fromisoformat(r[3]), r[4]) for r in rows]

    def queue_empty(self):
        return self._db.execute("SELECT 1 FROM jobs WHERE status = 'pending' LIMIT 1").fetchone() is None

    def finish_job(self, job_id, status="done"):
        with self._db:
            self._db.execute("UPDATE jobs SET status = ? WHERE id = ?", (status, job_id))

    def fail_attempt(self, job_id):
        """Conta uma tentativa; devolve True quando a mensagem deve desistir."""
        with self._db:
            self._db.execute("UPDATE jobs SET attempts = attempts + 1 WHERE id = ?", (job_id,))
            attempts = self._db.execute("SELECT attempts FROM jobs WHERE id = ?", (job_id,)).fetchone()[0]
            if attempts >= MAX_ATTEMPTS:
                self._db.execute("UPDATE jobs SET status = 'failed' WHERE id = ?", (job_id,))
                return True
        return False

    # ---- perguntas com botoes ----------------------------------------
    def save_choice(self, chat_id, payload, now):
        # Token curto porque o callback_data do Telegram tem limite de 64 bytes.
        token = secrets.token_hex(4)
        with self._db:
            self._db.execute(
                "INSERT INTO choices (token, chat_id, payload, created_at) VALUES (?, ?, ?, ?)",
                (token, chat_id, json.dumps(payload), now.isoformat()))
        return token

    def take_choice(self, token, chat_id):
        """Le e apaga a pergunta, para que dois toques nao lancem duas vezes."""
        with self._db:
            row = self._db.execute(
                "SELECT payload FROM choices WHERE token = ? AND chat_id = ?", (token, chat_id)).fetchone()
            if row is None:
                return None
            self._db.execute("DELETE FROM choices WHERE token = ?", (token,))
        return json.loads(row[0])

    # ---- alertas ja enviados -----------------------------------------
    def sent_alert_keys(self):
        return {tuple(json.loads(r[0])) for r in self._db.execute("SELECT key FROM sent_alerts")}

    def mark_alert_sent(self, key, now):
        with self._db:
            self._db.execute(
                "INSERT OR IGNORE INTO sent_alerts (key, sent_at) VALUES (?, ?)",
                (json.dumps(list(key)), now.isoformat()))


class Job:
    __slots__ = ("id", "chat_id", "text", "sent_at", "attempts")

    def __init__(self, id, chat_id, text, sent_at, attempts):
        self.id, self.chat_id, self.text, self.sent_at, self.attempts = id, chat_id, text, sent_at, attempts
