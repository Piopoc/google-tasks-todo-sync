"""Sessioni HTTP con tentativi automatici per gli intoppi di rete temporanei."""
from __future__ import annotations

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# Metodi che si possono ripetere senza effetti collaterali. POST resta escluso:
# se una creazione va in timeout il server potrebbe averla eseguita comunque,
# e ripeterla creerebbe un duplicato (ci pensa il giro successivo).
SAFE_METHODS = frozenset({"GET", "PATCH", "DELETE", "HEAD", "OPTIONS"})


def session(retry_post: bool = False) -> requests.Session:
    """retry_post=True solo per le richieste di token, che non modificano nulla."""
    methods = SAFE_METHODS | {"POST"} if retry_post else SAFE_METHODS
    retry = Retry(
        total=3,
        backoff_factor=2,  # attese di circa 2, 4, 8 secondi
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=methods,
        respect_retry_after_header=True,
        raise_on_status=False,  # dopo l'ultimo tentativo decide raise_for_status()
    )
    s = requests.Session()
    s.mount("https://", HTTPAdapter(max_retries=retry))
    return s
