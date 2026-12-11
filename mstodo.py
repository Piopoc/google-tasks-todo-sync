"""Client minimale per Microsoft To Do (Microsoft Graph), account Microsoft personale."""
from __future__ import annotations

import html
import re
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

import net
from model import Sub, Task, normalize_notes, parse_time

GRAPH = "https://graph.microsoft.com/v1.0"
TOKEN_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/token"
SCOPES = "Tasks.ReadWrite offline_access"
TIMEOUT = 30


class MicrosoftTodo:
    name = "microsoft"

    def __init__(self, client_id: str, refresh_tokens: list[str], list_name: str | None = None, tz: str = "Europe/Rome"):
        self.new_refresh_token, access = self._login(client_id, refresh_tokens)
        self.s = net.session()
        self.s.headers["Authorization"] = f"Bearer {access}"
        self.tz = ZoneInfo(tz)
        self.list_id = self._find_list(list_name)

    @staticmethod
    def _login(client_id: str, refresh_tokens: list[str]) -> tuple[str | None, str]:
        """Prova i refresh token in ordine (prima quello salvato, poi quello nei secret)."""
        last = None
        auth = net.session(retry_post=True)
        for token in refresh_tokens:
            r = auth.post(
                TOKEN_URL,
                data={"client_id": client_id, "grant_type": "refresh_token", "refresh_token": token, "scope": SCOPES},
                timeout=TIMEOUT,
            )
            if r.ok:
                data = r.json()
                return data.get("refresh_token"), data["access_token"]
            last = r
        last.raise_for_status()
        raise RuntimeError("Nessun refresh token Microsoft valido")

    def _get_all(self, url: str) -> list[dict]:
        items: list[dict] = []
        while url:
            r = self.s.get(url, timeout=TIMEOUT)
            r.raise_for_status()
            data = r.json()
            items += data.get("value", [])
            url = data.get("@odata.nextLink")
        return items

    def _find_list(self, name: str | None) -> str:
        for lst in self._get_all(f"{GRAPH}/me/todo/lists"):
            if (name and lst["displayName"] == name) or (not name and lst.get("wellknownListName") == "defaultList"):
                return lst["id"]
        raise RuntimeError(f"Lista Microsoft To Do non trovata: {name or 'predefinita'}")

    def _url(self, task_id: str = "") -> str:
        base = f"{GRAPH}/me/todo/lists/{self.list_id}/tasks"
        return f"{base}/{task_id}" if task_id else base

    def list_tasks(self) -> list[Task]:
        tasks = []
        for raw in self._get_all(f"{self._url()}?$top=100&$expand=checklistItems"):
            task = self._to_task(raw)
            items = raw.get("checklistItems")
            if items is None:  # $expand non applicato: li chiediamo a parte
                items = self._get_all(f"{self._url(task.id)}/checklistItems")
            task.steps = [self._to_sub(i) for i in items]
            tasks.append(task)
        return tasks

    def _steps_url(self, task_id: str, step_id: str = "") -> str:
        base = f"{self._url(task_id)}/checklistItems"
        return f"{base}/{step_id}" if step_id else base

    def create_step(self, task_id: str, sub: Sub) -> Sub:
        r = self.s.post(self._steps_url(task_id), json=self._sub_body(sub), timeout=TIMEOUT)
        r.raise_for_status()
        return self._to_sub(r.json())

    def update_step(self, task_id: str, step_id: str, sub: Sub) -> Sub:
        r = self.s.patch(self._steps_url(task_id, step_id), json=self._sub_body(sub), timeout=TIMEOUT)
        r.raise_for_status()
        return self._to_sub(r.json())

    def delete_step(self, task_id: str, step_id: str) -> None:
        r = self.s.delete(self._steps_url(task_id, step_id), timeout=TIMEOUT)
        if r.status_code != 404:
            r.raise_for_status()

    @staticmethod
    def _sub_body(sub: Sub) -> dict:
        return {"displayName": sub.title, "isChecked": sub.completed}

    @staticmethod
    def _to_sub(i: dict) -> Sub:
        return Sub(i["id"], i.get("displayName", ""), bool(i.get("isChecked")))

    def create(self, task: Task) -> Task:
        body = {k: v for k, v in self._body(task).items() if v is not None}
        r = self.s.post(self._url(), json=body, timeout=TIMEOUT)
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

    def _to_task(self, t: dict) -> Task:
        body = t.get("body") or {}
        notes = body.get("content", "")
        if body.get("contentType") == "html":
            notes = html.unescape(re.sub(r"<[^>]+>", "", notes))
        return Task(
            id=t["id"],
            title=t.get("title", ""),
            notes=normalize_notes(notes),
            completed=t.get("status") == "completed",
            due=self._read_due(t.get("dueDateTime")),
            updated=parse_time(t["lastModifiedDateTime"]),
        )

    def _read_due(self, due: dict | None) -> str | None:
        # To Do salva la scadenza come "mezzanotte locale", spesso espressa in UTC
        # (es. 2026-12-09T23:00 UTC = 10 dicembre a Roma): riconvertiamo in ora locale.
        if not due:
            return None
        if due.get("timeZone", "UTC") == "UTC":
            return parse_time(due["dateTime"]).astimezone(self.tz).date().isoformat()
        return due["dateTime"][:10]

    def _body(self, task: Task) -> dict:
        due = None
        if task.due:
            local_midnight = datetime.combine(datetime.fromisoformat(task.due).date(), time(0), self.tz)
            utc = local_midnight.astimezone(timezone.utc)
            due = {"dateTime": utc.strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": "UTC"}
        return {
            "title": task.title,
            "body": {"content": task.notes, "contentType": "text"},
            "status": "completed" if task.completed else "notStarted",
            "dueDateTime": due,
        }
