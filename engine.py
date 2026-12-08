"""Logica di sincronizzazione bidirezionale, indipendente dalle API.

Lo stato contiene, per ogni attività collegata, gli ID sui due servizi e
l'impronta (fingerprint) di ciascun lato com'era all'ultima sincronizzazione:

    {"pairs": [{"g": "<id google>", "m": "<id microsoft>", "gh": "<hash>", "mh": "<hash>"}]}

Un lato è "cambiato" se la sua impronta attuale differisce da quella salvata.
Dopo ogni scrittura salviamo l'impronta di ciò che l'API ha restituito, quindi
la copia appena scritta non sembra una modifica e non rimbalza indietro.

Lo stato viene aggiornato subito dopo ogni operazione: se lo script si
interrompe a metà, quello che è stato fatto resta registrato (niente duplicati).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from model import Task


class MassDeleteError(RuntimeError):
    """Troppe cancellazioni in un colpo solo: probabilmente un errore, non un'azione voluta."""


@dataclass
class Report:
    counts: dict[str, int] = field(default_factory=dict)

    def add(self, what: str) -> None:
        self.counts[what] = self.counts.get(what, 0) + 1

    def summary(self) -> str:
        return ", ".join(f"{k}: {v}" for k, v in sorted(self.counts.items())) or "nessuna modifica"


def resolve_conflict(g: Task, m: Task) -> str:
    """La stessa attività è cambiata su entrambi i lati dall'ultima sincronizzazione.

    Restituisce "google" se deve vincere la versione di Google Tasks,
    "microsoft" se deve vincere quella di Microsoft To Do.
    """
    # Vince l'ultima modifica. A pari merito vince Microsoft (cioè il telefono).
    return "google" if g.updated > m.updated else "microsoft"


def _title_key(title: str) -> str:
    return " ".join(title.lower().split())


def sync(google, microsoft, state: dict, max_delete_ratio: float = 0.3) -> Report:
    report = Report()
    pairs: list[dict] = state.setdefault("pairs", [])
    g_tasks = {t.id: t for t in google.list_tasks()}
    m_tasks = {t.id: t for t in microsoft.list_tasks()}

    # 0. Freno di sicurezza: se "sparisce" mezza lista è più probabile un errore
    #    (lista sbagliata, API strana) che una pulizia voluta: non cancelliamo nulla.
    gone = [
        p for p in pairs
        if p["g"] not in g_tasks or g_tasks[p["g"]].deleted or p["m"] not in m_tasks
    ]
    if len(gone) > 3 and len(gone) > max_delete_ratio * len(pairs):
        raise MassDeleteError(f"{len(gone)} attività su {len(pairs)} risultano cancellate: mi fermo per sicurezza")

    # 1. Attività già collegate
    for p in list(pairs):
        g = g_tasks.pop(p["g"], None)
        m = m_tasks.pop(p["m"], None)
        g_alive = g is not None and not g.deleted
        m_alive = m is not None

        if not g_alive or not m_alive:
            if m_alive:
                microsoft.delete(m.id)
                report.add("eliminate su Microsoft")
            if g_alive:
                google.delete(g.id)
                report.add("eliminate su Google")
            pairs.remove(p)
            continue

        g_changed = g.fingerprint() != p["gh"]
        m_changed = m.fingerprint() != p["mh"]
        winner = None
        if g_changed and m_changed and g.fingerprint() != m.fingerprint():
            winner = resolve_conflict(g, m)
            report.add("conflitti")
        elif g_changed and not m_changed:
            winner = "google"
        elif m_changed and not g_changed:
            winner = "microsoft"

        if winner == "google":
            m = microsoft.update(m.id, g)
            report.add("aggiornate su Microsoft")
        elif winner == "microsoft":
            g = google.update(g.id, m)
            report.add("aggiornate su Google")
        p["gh"], p["mh"] = g.fingerprint(), m.fingerprint()

    # 2. Attività nuove (non ancora collegate). Ignoriamo quelle già completate
    #    per non importare tutto lo storico. Prima proviamo ad abbinarle per titolo,
    #    così al primo avvio le attività già presenti su entrambi i lati non si duplicano.
    new_g = [t for t in g_tasks.values() if not t.deleted and not t.completed and t.title.strip()]
    m_by_title: dict[str, list[Task]] = {}
    for t in m_tasks.values():
        if not t.completed and t.title.strip():
            m_by_title.setdefault(_title_key(t.title), []).append(t)

    for g in new_g:
        bucket = m_by_title.get(_title_key(g.title))
        if bucket:
            m = bucket.pop(0)
            report.add("abbinate per titolo")
        else:
            m = microsoft.create(g)
            report.add("create su Microsoft")
        pairs.append({"g": g.id, "m": m.id, "gh": g.fingerprint(), "mh": m.fingerprint()})

    for bucket in m_by_title.values():
        for m in bucket:
            g = google.create(m)
            report.add("create su Google")
            pairs.append({"g": g.id, "m": m.id, "gh": g.fingerprint(), "mh": m.fingerprint()})

    return report
