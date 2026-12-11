"""Rappresentazione comune di un'attività, indipendente dal servizio."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class Task:
    id: str
    title: str
    notes: str = ""
    completed: bool = False
    due: str | None = None  # "YYYY-MM-DD" (solo la data: Google Tasks ignora l'ora)
    updated: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    deleted: bool = False
    parent: str | None = None  # Google: ID dell'attività madre se è una sottoattività
    position: str = ""  # Google: ordine tra sorelle (stringa confrontabile)
    steps: list["Sub"] | None = None  # Microsoft: i "passaggi" (checklistItems)

    def fingerprint(self) -> str:
        """Hash dei soli campi sincronizzati: serve a capire se un lato è cambiato."""
        payload = json.dumps(
            [self.title.strip(), normalize_notes(self.notes), self.completed, self.due]
        )
        return hashlib.sha256(payload.encode()).hexdigest()[:16]


@dataclass
class Sub:
    """Sottoelemento: sottoattività su Google, "passaggio" su Microsoft To Do.

    I passaggi hanno solo testo e spunta, quindi si sincronizzano solo quelli.
    """
    id: str
    title: str
    completed: bool = False
    deleted: bool = False

    def fingerprint(self) -> str:
        payload = json.dumps([self.title.strip(), self.completed])
        return hashlib.sha256(payload.encode()).hexdigest()[:16]


def normalize_notes(text: str | None) -> str:
    return (text or "").replace("\r\n", "\n").strip()


def parse_time(value: str) -> datetime:
    """Legge i timestamp ISO di entrambe le API (Microsoft usa 7 cifre decimali)."""
    value = value.replace("Z", "+00:00")
    value = re.sub(r"(\.\d{6})\d+", r"\1", value)
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
