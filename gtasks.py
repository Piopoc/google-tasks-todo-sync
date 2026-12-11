"""Client minimale per l'API di Google Tasks."""
from __future__ import annotations

import net
from model import Sub, Task, normalize_notes, parse_time

API = "https://tasks.googleapis.com/tasks/v1"
TOKEN_URL = "https://oauth2.googleapis.com/token"
TIMEOUT = 30


class GoogleTasks:
    name = "google"

    def __init__(self, client_id: str, client_secret: str, refresh_token: str, list_id: str = "@default"):
        r = net.session(retry_post=True).post(
            TOKEN_URL,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
            timeout=TIMEOUT,
        )
        r.raise_for_status()
        self.s = net.session()
        self.s.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        self.list_id = list_id

    def _url(self, task_id: str = "") -> str:
        base = f"{API}/lists/{self.list_id}/tasks"
        return f"{base}/{task_id}" if task_id else base

    def list_tasks(self) -> list[Task]:
        tasks: list[Task] = []
        page = None
        while True:
            params = {"showCompleted": "true", "showHidden": "true", "showDeleted": "true", "maxResults": 100}
            if page:
                params["pageToken"] = page
            r = self.s.get(self._url(), params=params, timeout=TIMEOUT)
            r.raise_for_status()
            data = r.json()
            tasks += [self._to_task(t) for t in data.get("items", [])]
            page = data.get("nextPageToken")
            if not page:
                return tasks

    def create(self, task: Task) -> Task:
        r = self.s.post(self._url(), json=self._body(task), timeout=TIMEOUT)
        r.raise_for_status()
        return self._to_task(r.json())

    def update(self, task_id: str, task: Task) -> Task:
        r = self.s.patch(self._url(task_id), json=self._body(task), timeout=TIMEOUT)
        r.raise_for_status()
        return self._to_task(r.json())

    def delete(self, task_id: str) -> None:
        r = self.s.delete(self._url(task_id), timeout=TIMEOUT)
        if r.status_code != 404:
            r.raise_for_status()

    def create_sub(self, parent_id: str, sub: Sub, previous: str | None = None) -> Sub:
        params = {"parent": parent_id}
        if previous:
            params["previous"] = previous
        r = self.s.post(self._url(), params=params, json=self._sub_body(sub), timeout=TIMEOUT)
        r.raise_for_status()
        return self._to_sub(r.json())

    def update_sub(self, task_id: str, sub: Sub) -> Sub:
        # Solo titolo e stato: note e scadenza della sottoattività restano intatte.
        r = self.s.patch(self._url(task_id), json=self._sub_body(sub), timeout=TIMEOUT)
        r.raise_for_status()
        return self._to_sub(r.json())

    @staticmethod
    def _sub_body(sub: Sub) -> dict:
        body = {"title": sub.title, "status": "completed" if sub.completed else "needsAction"}
        if not sub.completed:
            body["completed"] = None
        return body

    @staticmethod
    def _to_sub(t: dict) -> Sub:
        return Sub(t["id"], t.get("title", ""), t.get("status") == "completed", t.get("deleted", False))

    @staticmethod
    def _to_task(t: dict) -> Task:
        return Task(
            id=t["id"],
            title=t.get("title", ""),
            notes=normalize_notes(t.get("notes")),
            completed=t.get("status") == "completed",
            due=t["due"][:10] if t.get("due") else None,
            updated=parse_time(t["updated"]),
            deleted=t.get("deleted", False),
            parent=t.get("parent"),
            position=t.get("position", ""),
        )

    @staticmethod
    def _body(task: Task) -> dict:
        body = {
            "title": task.title,
            "notes": task.notes or None,
            "status": "completed" if task.completed else "needsAction",
            "due": f"{task.due}T00:00:00.000Z" if task.due else None,
        }
        if not task.completed:
            body["completed"] = None  # necessario per "riaprire" un'attività completata
        return body
