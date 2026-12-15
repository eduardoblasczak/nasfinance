"""Ponto de entrada: python -m nasagent (no servidor caseiro).

Le a configuracao do ambiente, faz long polling no Telegram e, a cada volta,
cuida da fila da IA e da energia do PC. Erros de rede nao derrubam o
processo: o bot espera um pouco e tenta de novo, e o systemd reinicia se
algo inesperado acontecer.
"""

import logging
import os
import sys
import time

from .bot import Bot
from .config import ConfigError, load
from .llm import OllamaClient
from .nasfinance import NasFinanceClient
from .pc import CommandPc
from .store import Store
from .telegram import TelegramClient, TelegramError
from .web import TransportError

log = logging.getLogger("nasagent")

# Com fila pendente o loop volta mais rapido, para perceber logo que o PC ligou.
POLL_IDLE = 50
POLL_BUSY = 10


def build(cfg):
    store = Store(cfg.db_path)
    bot = Bot(
        TelegramClient(cfg.telegram_token),
        NasFinanceClient(cfg.nasfinance_url, cfg.shortcut_token,
                         cf_client_id=cfg.cf_access_client_id, cf_client_secret=cfg.cf_access_client_secret),
        OllamaClient(cfg.ollama_url, cfg.ollama_model),
        CommandPc(cfg.pc_wake_command, cfg.pc_status_command, cfg.pc_shutdown_command),
        store,
        allowed_user_ids=cfg.allowed_user_ids,
        default_account=cfg.default_account,
    )
    return bot, store


def run_once(bot, store):
    busy = not store.queue_empty() or store.get("model_loaded") or store.get("woken_by_agent")
    updates = bot.tg.get_updates(store.telegram_offset(), timeout=POLL_BUSY if busy else POLL_IDLE)
    for update in updates:
        # Avanca o offset antes de tratar: se uma mensagem derrubar o bot,
        # ela nao volta em loop no proximo start.
        store.set_telegram_offset(update["update_id"] + 1)
        try:
            bot.handle_update(update)
        except Exception:  # noqa: BLE001 - uma mensagem ruim nao para as outras
            log.exception("falha ao tratar update %s", update.get("update_id"))
    bot.tick()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        cfg = load(os.environ)
    except ConfigError as err:
        print("nasagent: %s" % err, file=sys.stderr)
        return 2
    bot, store = build(cfg)
    log.info("bot iniciado: %r", cfg)
    while True:
        try:
            run_once(bot, store)
        except (TransportError, TelegramError) as err:
            log.warning("rede: %s; tentando de novo em 15 s", err)
            time.sleep(15)


if __name__ == "__main__":
    sys.exit(main())
