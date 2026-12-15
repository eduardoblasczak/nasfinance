"""Transporte falso para os testes: grava as chamadas e devolve respostas prontas."""

import json


class FakeTransport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append({
            "method": method, "url": url, "headers": headers,
            "json": json.loads(body) if body else None, "timeout": timeout,
        })
        status, data = self.responses.pop(0)
        if isinstance(data, Exception):
            raise data
        return status, (json.dumps(data).encode() if data is not None else b"")
