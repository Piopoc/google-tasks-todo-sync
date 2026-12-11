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

from model import Sub, Task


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


def resolve_sub_conflict(g: Sub, m: Sub) -> str:
    """Come resolve_conflict, per i sottoelementi.

    I passaggi di To Do non hanno un orario di ultima modifica, quindi non si può
    applicare "vince l'ultima modifica": vince sempre il telefono (Microsoft).
    """
    return "microsoft"


def _title_key(title: str) -> str:
    return " ".join(title.lower().split())


class _GoogleSubs:
    """Operazioni sulle sottoattività Google di una singola attività madre."""

    def __init__(self, google, parent_id: str, last_child: str | None):
        self.google, self.parent, self.last = google, parent_id, last_child

    def create(self, item: Sub) -> Sub:
        # "previous" accoda la nuova sottoattività in fondo, mantenendo l'ordine.
        new = self.google.create_sub(self.parent, item, previous=self.last)
        self.last = new.id
        return new

    def update(self, item_id: str, item: Sub) -> Sub:
        return self.google.update_sub(item_id, item)

    def delete(self, item_id: str) -> None:
        self.google.delete(item_id)


class _MicrosoftSteps:
    """Operazioni sui passaggi (checklistItems) di una singola attività To Do."""

    def __init__(self, microsoft, task_id: str):
        self.microsoft, self.task = microsoft, task_id

    def create(self, item: Sub) -> Sub:
        return self.microsoft.create_step(self.task, item)

    def update(self, item_id: str, item: Sub) -> Sub:
        return self.microsoft.update_step(self.task, item_id, item)

    def delete(self, item_id: str) -> None:
        self.microsoft.delete_step(self.task, item_id)


def _sync_level(g_items: dict, m_items: dict, pairs: list[dict], g_ops, m_ops,
                resolve, report: Report, suffix: str = "", skip_completed_new: bool = True) -> None:
    """Sincronizza due insiemi di elementi (attività o sottoelementi).

    g_items/m_items: {id: elemento}, vengono svuotati man mano.
    g_ops/m_ops: oggetti con create(elem), update(id, elem), delete(id).
    pairs: le coppie già note, aggiornate subito dopo ogni operazione.
    """
    # 1. Elementi già collegati
    for p in list(pairs):
        g = g_items.pop(p["g"], None)
        m = m_items.pop(p["m"], None)
        g_alive = g is not None and not g.deleted
        m_alive = m is not None and not m.deleted

        if not g_alive or not m_alive:
            if m_alive:
                m_ops.delete(m.id)
                report.add("eliminate su Microsoft" + suffix)
            if g_alive:
                g_ops.delete(g.id)
                report.add("eliminate su Google" + suffix)
            pairs.remove(p)
            continue

        g_changed = g.fingerprint() != p["gh"]
        m_changed = m.fingerprint() != p["mh"]
        winner = None
        if g_changed and m_changed and g.fingerprint() != m.fingerprint():
            winner = resolve(g, m)
            report.add("conflitti" + suffix)
        elif g_changed and not m_changed:
            winner = "google"
        elif m_changed and not g_changed:
            winner = "microsoft"

        if winner == "google":
            m = m_ops.update(m.id, g)
            report.add("aggiornate su Microsoft" + suffix)
        elif winner == "microsoft":
            g = g_ops.update(g.id, m)
            report.add("aggiornate su Google" + suffix)
        p["gh"], p["mh"] = g.fingerprint(), m.fingerprint()

    # 2. Elementi nuovi. Per le attività ignoriamo quelle già completate (niente
    #    storico); per i sottoelementi no, fanno parte del memo. Prima proviamo ad
    #    abbinarli per titolo, così al primo avvio non si duplicano.
    def wanted(t) -> bool:
        return not t.deleted and t.title.strip() and not (skip_completed_new and t.completed)

    new_g = [t for t in g_items.values() if wanted(t)]
    m_by_title: dict[str, list] = {}
    for t in m_items.values():
        if wanted(t):
            m_by_title.setdefault(_title_key(t.title), []).append(t)

    for g in new_g:
        bucket = m_by_title.get(_title_key(g.title))
        if bucket:
            m = bucket.pop(0)
            report.add("abbinate per titolo" + suffix)
        else:
            m = m_ops.create(g)
            report.add("create su Microsoft" + suffix)
        pairs.append({"g": g.id, "m": m.id, "gh": g.fingerprint(), "mh": m.fingerprint()})

    for bucket in m_by_title.values():
        for m in bucket:
            g = g_ops.create(m)
            report.add("create su Google" + suffix)
            pairs.append({"g": g.id, "m": m.id, "gh": g.fingerprint(), "mh": m.fingerprint()})


def sync(google, microsoft, state: dict, max_delete_ratio: float = 0.3) -> Report:
    report = Report()
    pairs: list[dict] = state.setdefault("pairs", [])

    # Google restituisce attività e sottoattività nella stessa lista: le separiamo.
    all_g = sorted(google.list_tasks(), key=lambda t: t.position)
    g_tasks = {t.id: t for t in all_g if not t.parent}
    g_children: dict[str, dict[str, Sub]] = {}
    for t in all_g:
        if t.parent:
            g_children.setdefault(t.parent, {})[t.id] = Sub(t.id, t.title, t.completed, t.deleted)
    m_all = {t.id: t for t in microsoft.list_tasks()}
    m_tasks = dict(m_all)

    # 0a. Migrazione: le versioni precedenti trattavano le sottoattività Google come
    #     attività normali e le copiavano su To Do come attività separate. Ora
    #     diventano passaggi: rimuoviamo la copia separata e scolleghiamo la coppia.
    for p in list(pairs):
        if p["g"] in g_tasks or not any(p["g"] in c for c in g_children.values()):
            continue
        if p["m"] in m_tasks:
            microsoft.delete(p["m"])
            m_tasks.pop(p["m"])
        pairs.remove(p)
        report.add("sottoattività Google convertite in passaggi")

    # 0b. Freno di sicurezza: se "sparisce" mezza lista è più probabile un errore
    #     (lista sbagliata, API strana) che una pulizia voluta: non cancelliamo nulla.
    gone = [
        p for p in pairs
        if p["g"] not in g_tasks or g_tasks[p["g"]].deleted or p["m"] not in m_tasks
    ]
    if len(gone) > 3 and len(gone) > max_delete_ratio * len(pairs):
        raise MassDeleteError(f"{len(gone)} attività su {len(pairs)} risultano cancellate: mi fermo per sicurezza")

    # 1. Attività
    _sync_level(g_tasks, m_tasks, pairs, google, microsoft, resolve_conflict, report)

    # 2. Sottoelementi di ogni attività collegata (anche di quelle appena create)
    for p in pairs:
        g_subs = g_children.get(p["g"], {})
        m_task = m_all.get(p["m"])
        if m_task is not None and m_task.steps is None:
            continue  # passaggi non letti: meglio non toccare nulla che cancellare per errore
        m_steps = {s.id: s for s in m_task.steps} if m_task else {}  # None = attività appena creata
        if not g_subs and not m_steps and not p.get("c"):
            continue
        last_child = next(reversed(g_subs), None)
        _sync_level(
            dict(g_subs), m_steps, p.setdefault("c", []),
            _GoogleSubs(google, p["g"], last_child), _MicrosoftSteps(microsoft, p["m"]),
            resolve_sub_conflict, report, suffix=" (sottoelementi)", skip_completed_new=False,
        )

    return report
