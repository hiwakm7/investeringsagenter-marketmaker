"""Gemensamt för alla tester: inget riktigt nätverk.

Testerna ska gå helt offline. Annars förbrukar de API-kvoter (t.ex. Twelve Datas 800 anrop/dag)
och blir beroende av externa tjänster. Varje försök att nå internet via requests ger ett fel
direkt; koden ska hantera det precis som ett nätverksfel i verkligheten.
"""
import pytest
import requests


class NetworkDisabled(requests.ConnectionError):
    pass


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def blocked(self, method, url, *args, **kwargs):
        raise NetworkDisabled(f"Nätverk avstängt i tester: {method} {url}")
    monkeypatch.setattr(requests.sessions.Session, "request", blocked)
