"""Test della logica di sync con due servizi finti in memoria (nessuna rete)."""
import itertools
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine import MassDeleteError, sync  # noqa: E402
from model import Sub, Task  # noqa: E402

_ids = itertools.count()


class FakeService:
    def __init__(self, prefix, tasks=()):
        self.prefix = prefix
        self.tasks = {t.id: t for t in tasks}
        self.writes = 0

    def list_tasks(self):
        return [replace(t) for t in self.tasks.values()]

    def create(self, task):
        new = replace(task, id=f"{self.prefix}{next(_ids)}", deleted=False)
        self.tasks[new.id] = new
        self.writes += 1
        return replace(new)

    def update(self, task_id, task):
        self.tasks[task_id] = replace(task, id=task_id, deleted=False)
        self.writes += 1
        return replace(self.tasks[task_id])

    def delete(self, task_id):
        self.tasks.pop(task_id, None)
        self.writes += 1

    def edit(self, task_id, **changes):
        self.tasks[task_id] = replace(self.tasks[task_id], **changes)

    def by_title(self, title):
        return next(t for t in self.tasks.values() if t.title == title)


class FakeGoogle(FakeService):
    """Le sottoattività stanno nella stessa lista, con il campo parent."""

    def create_sub(self, parent_id, sub, previous=None):
        new = Task(f"{self.prefix}{next(_ids)}", sub.title, completed=sub.completed,
                   parent=parent_id, position=f"{next(_ids):08d}")
        self.tasks[new.id] = new
        self.writes += 1
        return Sub(new.id, new.title, new.completed)

    def update_sub(self, task_id, sub):
        self.tasks[task_id] = replace(self.tasks[task_id], title=sub.title, completed=sub.completed)
        self.writes += 1
        return Sub(task_id, sub.title, sub.completed)

    def subs_of(self, parent_id):
        return [t for t in self.tasks.values() if t.parent == parent_id and not t.deleted]


class FakeMicrosoft(FakeService):
    """I passaggi sono salvati a parte, per attività."""

    def __init__(self, prefix, tasks=(), steps=None):
        super().__init__(prefix, tasks)
        self.steps = {tid: {s.id: s for s in lst} for tid, lst in (steps or {}).items()}

    def list_tasks(self):
        return [replace(t, steps=[replace(s) for s in self.steps.get(t.id, {}).values()])
                for t in self.tasks.values()]

    def create_step(self, task_id, sub):
        new = Sub(f"{self.prefix}s{next(_ids)}", sub.title, sub.completed)
        self.steps.setdefault(task_id, {})[new.id] = new
        self.writes += 1
        return replace(new)

    def update_step(self, task_id, step_id, sub):
        self.steps[task_id][step_id] = Sub(step_id, sub.title, sub.completed)
        self.writes += 1
        return replace(self.steps[task_id][step_id])

    def delete_step(self, task_id, step_id):
        self.steps.get(task_id, {}).pop(step_id, None)
        self.writes += 1


class SubItemsTest(unittest.TestCase):
    def setUp(self):
        self.g = FakeGoogle("g", [Task("gp", "Spesa", position="1")])
        self.m = FakeMicrosoft("m", [Task("mp", "Spesa")],
                               steps={"mp": [Sub("ms1", "Latte"), Sub("ms2", "Pane", completed=True)]})
        self.state = {}
        sync(self.g, self.m, self.state)

    def test_steps_become_google_subtasks(self):
        subs = self.g.subs_of("gp")
        self.assertEqual(sorted((t.title, t.completed) for t in subs), [("Latte", False), ("Pane", True)])

    def test_google_subtask_becomes_step(self):
        self.g.create_sub("gp", Sub("", "Uova"))
        sync(self.g, self.m, self.state)
        self.assertIn("Uova", [s.title for s in self.m.steps["mp"].values()])

    def test_check_propagates_without_echo(self):
        self.m.steps["mp"]["ms1"] = Sub("ms1", "Latte", completed=True)
        sync(self.g, self.m, self.state)
        latte = next(t for t in self.g.subs_of("gp") if t.title == "Latte")
        self.assertTrue(latte.completed)
        writes = (self.g.writes, self.m.writes)
        report = sync(self.g, self.m, self.state)
        self.assertEqual((self.g.writes, self.m.writes), writes)
        self.assertEqual(report.summary(), "nessuna modifica")

    def test_deleted_step_deletes_google_subtask(self):
        del self.m.steps["mp"]["ms2"]
        sync(self.g, self.m, self.state)
        self.assertEqual([t.title for t in self.g.subs_of("gp")], ["Latte"])

    def test_unread_steps_never_delete(self):
        self.m.list_tasks = lambda: [replace(t, steps=None) for t in self.m.tasks.values()]
        sync(self.g, self.m, self.state)
        self.assertEqual(len(self.g.subs_of("gp")), 2)


class MigrationTest(unittest.TestCase):
    def test_flattened_google_subtask_becomes_step(self):
        # Prima della modifica: la sottoattività "Latte" era stata copiata come attività separata.
        g = FakeGoogle("g", [Task("gp", "Spesa", position="1"), Task("gc", "Latte", parent="gp", position="2")])
        m = FakeMicrosoft("m", [Task("mp", "Spesa"), Task("mc", "Latte")])
        latte = Task("x", "Latte")
        state = {"pairs": [
            {"g": "gp", "m": "mp", "gh": Task("x", "Spesa").fingerprint(), "mh": Task("x", "Spesa").fingerprint()},
            {"g": "gc", "m": "mc", "gh": latte.fingerprint(), "mh": latte.fingerprint()},
        ]}
        report = sync(g, m, state)
        self.assertNotIn("mc", m.tasks)  # copia separata rimossa
        self.assertEqual([s.title for s in m.steps["mp"].values()], ["Latte"])  # ora è un passaggio
        self.assertEqual(report.counts["sottoattività Google convertite in passaggi"], 1)


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.g = FakeService("g", [Task("g-a", "Comprare il latte")])
        self.m = FakeService("m", [Task("m-b", "Chiamare Luca", due="2026-12-10")])
        self.state = {}
        sync(self.g, self.m, self.state)

    def test_new_tasks_are_copied_both_ways(self):
        self.assertEqual(self.m.by_title("Comprare il latte").title, "Comprare il latte")
        self.assertEqual(self.g.by_title("Chiamare Luca").due, "2026-12-10")
        self.assertEqual(len(self.state["pairs"]), 2)

    def test_second_run_does_nothing(self):
        before = (self.g.writes, self.m.writes)
        report = sync(self.g, self.m, self.state)
        self.assertEqual((self.g.writes, self.m.writes), before)
        self.assertEqual(report.summary(), "nessuna modifica")

    def test_edit_propagates_without_echo(self):
        self.m.edit(self.m.by_title("Comprare il latte").id, completed=True)
        sync(self.g, self.m, self.state)
        self.assertTrue(self.g.by_title("Comprare il latte").completed)
        writes = (self.g.writes, self.m.writes)
        sync(self.g, self.m, self.state)
        self.assertEqual((self.g.writes, self.m.writes), writes)

    def test_delete_propagates(self):
        self.g.edit("g-a", deleted=True)
        sync(self.g, self.m, self.state)
        self.assertNotIn("Comprare il latte", [t.title for t in self.m.tasks.values()])
        self.assertEqual(len(self.state["pairs"]), 1)

    def test_title_matching_avoids_duplicates_on_first_run(self):
        g = FakeService("g", [Task("g1", "Pagare bolletta")])
        m = FakeService("m", [Task("m1", "pagare  Bolletta")])
        state = {}
        sync(g, m, state)
        self.assertEqual((len(g.tasks), len(m.tasks)), (1, 1))

    def test_conflict_last_modification_wins(self):
        from datetime import datetime, timezone
        m_id = self.m.by_title("Comprare il latte").id
        self.g.edit("g-a", title="Latte (G)", updated=datetime(2026, 12, 8, 10, tzinfo=timezone.utc))
        self.m.edit(m_id, title="Latte (M)", updated=datetime(2026, 12, 8, 11, tzinfo=timezone.utc))
        report = sync(self.g, self.m, self.state)
        self.assertEqual(report.counts["conflitti"], 1)
        self.assertEqual(self.g.tasks["g-a"].title, "Latte (M)")

    def test_mass_delete_guard(self):
        g = FakeService("g", [Task(f"g{i}", f"t{i}") for i in range(10)])
        m = FakeService("m")
        state = {}
        sync(g, m, state)
        m.tasks.clear()
        with self.assertRaises(MassDeleteError):
            sync(g, m, state)
        self.assertEqual(len(g.tasks), 10)


if __name__ == "__main__":
    unittest.main()
