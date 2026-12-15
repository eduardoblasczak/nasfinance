"""Transporte HTTP minimo, so com a biblioteca padrao.

Os clientes recebem o transporte por parametro para que os testes troquem a
rede por uma funcao falsa. O transporte nunca coloca a URL na excecao: a URL
do Telegram carrega o token do bot.
"""

import json
import urllib.error
import urllib.request


class TransportError(OSError):
    """Falha de rede (host fora do ar, timeout); sem URL na mensagem."""


def urllib_transport(method, url, headers, body, timeout):
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()
    except (urllib.error.URLError, TimeoutError, ConnectionError) as err:
        reason = getattr(err, "reason", err)
        raise TransportError("falha de rede: %s" % type(reason).__name__) from None


def call(transport, method, url, *, headers=None, payload=None, timeout=30):
    """Faz a chamada e devolve (status, json ou None)."""
    all_headers = {"Accept": "application/json", **(headers or {})}
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        all_headers["Content-Type"] = "application/json"
    status, raw = transport(method, url, all_headers, body, timeout)
    if not raw:
        return status, None
    try:
        return status, json.loads(raw.decode("utf-8"))
    except ValueError:
        return status, None
