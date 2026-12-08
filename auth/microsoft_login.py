"""Accesso a Microsoft (una tantum) con "device code": salva i secret su GitHub.

Uso:
    python auth/microsoft_login.py <Application (client) ID> --repo Piopoc/google-tasks-todo-sync
"""
import argparse
import time

import requests

from _gh import set_secret

BASE = "https://login.microsoftonline.com/consumers/oauth2/v2.0"
SCOPES = "Tasks.ReadWrite offline_access"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("client_id")
    p.add_argument("--repo", required=True)
    args = p.parse_args()

    r = requests.post(f"{BASE}/devicecode", data={"client_id": args.client_id, "scope": SCOPES}, timeout=30)
    r.raise_for_status()
    flow = r.json()
    print(f"\nApri {flow['verification_uri']} e inserisci il codice: {flow['user_code']}\n")

    while True:
        time.sleep(flow.get("interval", 5))
        r = requests.post(
            f"{BASE}/token",
            data={
                "client_id": args.client_id,
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": flow["device_code"],
            },
            timeout=30,
        )
        data = r.json()
        if r.ok:
            break
        if data.get("error") not in ("authorization_pending", "slow_down"):
            raise SystemExit(f"Errore: {data.get('error')}: {data.get('error_description')}")

    set_secret(args.repo, "MS_CLIENT_ID", args.client_id)
    set_secret(args.repo, "MS_REFRESH_TOKEN", data["refresh_token"])


if __name__ == "__main__":
    main()
