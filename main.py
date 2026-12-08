"""Punto di ingresso: legge i secret dall'ambiente, sincronizza, salva lo stato."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.fernet import Fernet

from engine import sync
from gtasks import GoogleTasks
from mstodo import MicrosoftTodo

# Lo stato è cifrato per intero: la repo è pubblica.
STATE_PATH = Path(__file__).with_name("state.enc")
LEGACY_PATH = Path(__file__).with_name("state.json")  # vecchio formato in chiaro
# Microsoft rinnova il refresh token a ogni accesso (validità 90 giorni).
# Lo salviamo solo ogni tanto, per non fare un commit a ogni esecuzione.
ROTATE_EVERY = timedelta(days=7)


def _dump(state: dict) -> str:
    return json.dumps(state, indent=2, sort_keys=True)


def load_state(fernet: Fernet) -> dict:
    if STATE_PATH.exists():
        return json.loads(fernet.decrypt(STATE_PATH.read_bytes().strip()))
    if LEGACY_PATH.exists():
        return json.loads(LEGACY_PATH.read_text())
    return {}


def save_state(fernet: Fernet, state: dict, original: str) -> None:
    # Fernet produce un testo diverso a ogni cifratura: riscriviamo il file solo
    # se il contenuto è davvero cambiato, altrimenti ogni giro farebbe un commit.
    if _dump(state) != original or not STATE_PATH.exists():
        STATE_PATH.write_bytes(fernet.encrypt(_dump(state).encode()) + b"\n")
    LEGACY_PATH.unlink(missing_ok=True)


def main() -> int:
    env = os.environ
    fernet = Fernet(env["STATE_KEY"])
    state = load_state(fernet)
    original = _dump(state)
    now = datetime.now(timezone.utc)

    saved = state.get("ms_token")
    candidates = []
    if saved:
        candidates.append(fernet.decrypt(saved["enc"].encode()).decode())
    candidates.append(env["MS_REFRESH_TOKEN"])

    google = GoogleTasks(
        env["GOOGLE_CLIENT_ID"],
        env["GOOGLE_CLIENT_SECRET"],
        env["GOOGLE_REFRESH_TOKEN"],
        list_id=env.get("GOOGLE_LIST_ID") or "@default",
    )
    microsoft = MicrosoftTodo(
        env["MS_CLIENT_ID"],
        candidates,
        list_name=env.get("MS_LIST_NAME") or None,
        tz=env.get("TIMEZONE") or "Europe/Rome",
    )

    token = microsoft.new_refresh_token
    if token and (not saved or now - datetime.fromisoformat(saved["saved_at"]) > ROTATE_EVERY):
        state["ms_token"] = {"enc": fernet.encrypt(token.encode()).decode(), "saved_at": now.isoformat()}

    try:
        report = sync(google, microsoft, state)
        print(f"Sincronizzazione completata: {report.summary()}")
    finally:
        save_state(fernet, state, original)
    return 0


if __name__ == "__main__":
    sys.exit(main())
