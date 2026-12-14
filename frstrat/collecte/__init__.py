"""Outil de collecte hebdomadaire des données publiques françaises (sous-paquet de fr-strat).

Les requêtes passent par `eustrat.http` (débit, reprises) ; on y pose le User-Agent de fr-strat
(`config/fr/settings.yaml`, `http.user_agent`) pour que les sites voient qui collecte.
"""
from eustrat import http as _http
from frstrat.config import settings as _settings

_http.session().headers["User-Agent"] = _settings()["http"]["user_agent"]
