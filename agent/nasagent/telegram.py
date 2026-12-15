"""Cliente da Bot API do Telegram (long polling, sem webhook).

Long polling porque o servidor fica atras do Cloudflare Tunnel e nao precisa
expor nenhuma rota nova para a internet: e o bot que vai buscar as mensagens.
"""

from . import web

API = "https://api.telegram.org/bot%s/%s"


class TelegramError(RuntimeError):
    pass


class TelegramClient:
    def __init__(self, token, transport=web.urllib_transport):
        self._token = token
        self._transport = transport

    def _call(self, method, payload, timeout=30):
        status, data = web.call(self._transport, "POST", API % (self._token, method),
                                payload=payload, timeout=timeout)
        if not isinstance(data, dict) or not data.get("ok"):
            description = data.get("description") if isinstance(data, dict) else None
            raise TelegramError("%s falhou (%s): %s" % (method, status, description or "sem detalhe"))
        return data["result"]

    def get_updates(self, offset, timeout=50):
        # O timeout HTTP precisa ser maior que o do long polling.
        return self._call("getUpdates", {
            "offset": offset,
            "timeout": timeout,
            "allowed_updates": ["message", "callback_query"],
        }, timeout=timeout + 10)

    def send_message(self, chat_id, text, buttons=None):
        payload = {"chat_id": chat_id, "text": text}
        if buttons:
            payload["reply_markup"] = keyboard(buttons)
        return self._call("sendMessage", payload)

    def edit_message(self, chat_id, message_id, text, buttons=None):
        payload = {"chat_id": chat_id, "message_id": message_id, "text": text,
                   "reply_markup": keyboard(buttons or [])}
        return self._call("editMessageText", payload)

    def answer_callback(self, callback_id, text=None):
        payload = {"callback_query_id": callback_id}
        if text:
            payload["text"] = text
        return self._call("answerCallbackQuery", payload)


def keyboard(rows):
    """[[("Nubank", "acct:ab12:0")]] -> inline_keyboard do Telegram."""
    return {"inline_keyboard": [[{"text": label, "callback_data": data} for label, data in row] for row in rows]}
