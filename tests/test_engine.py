"""Test della logica di sync con due servizi finti in memoria (nessuna rete)."""
import itertools
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine import MassDeleteError, sync  # noqa: E402
from model import Task  # noqa: E402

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
