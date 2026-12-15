"""Cliente do nasFinance para o canal de lancamento rapido.

Usa as mesmas rotas do Atalho do iPhone (/api/v1/quick-entry), com o mesmo
token Bearer e, quando o Cloudflare Access protege o dominio, um service
token proprio do bot.
"""

from decimal import Decimal

from . import web
from .fastpath import Options

BASE = "/api/v1/quick-entry"


class NasFinanceError(RuntimeError):
    def __init__(self, status, message, details=()):
        super().__init__("%s: %s" % (status, message))
        self.status = status
        self.message = message
        self.details = list(details)


class NasFinanceClient:
    def __init__(self, base_url, shortcut_token, *, cf_client_id=None, cf_client_secret=None,
                 transport=web.urllib_transport):
        self._base = base_url.rstrip("/")
        self._headers = {"Authorization": "Bearer " + shortcut_token}
        if cf_client_id:
            self._headers["CF-Access-Client-Id"] = cf_client_id
            self._headers["CF-Access-Client-Secret"] = cf_client_secret
        self._transport = transport

    def _call(self, method, path, payload=None):
        status, data = web.call(self._transport, method, self._base + path,
                                headers=self._headers, payload=payload)
        if status >= 400:
            data = data if isinstance(data, dict) else {}
            raise NasFinanceError(status, data.get("message") or "erro sem corpo", data.get("details") or ())
        return data

    def options(self):
        data = self._call("GET", BASE + "/options")
        return Options(
            accounts=tuple(data.get("accounts", ())),
            expense_categories=tuple(data.get("expenseCategories", ())),
            income_categories=tuple(data.get("incomeCategories", ())),
        )

    def quick_entry(self, body):
        """Lanca e devolve um resumo do que o servidor gravou."""
        data = self._call("POST", BASE, body)
        return Entry(
            id=data["id"],
            amount=Decimal(str(data["amount"])),
            flow=data["flow"],
            account=data.get("accountName"),
            category=data.get("categoryName"),
            occurred_on=data.get("occurredOn"),
        )

    def undo(self, entry_id):
        self._call("DELETE", "%s/%d" % (BASE, int(entry_id)))


class Entry:
    __slots__ = ("id", "amount", "flow", "account", "category", "occurred_on")

    def __init__(self, id, amount, flow, account, category, occurred_on):
        self.id, self.amount, self.flow = id, amount, flow
        self.account, self.category, self.occurred_on = account, category, occurred_on
