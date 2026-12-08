"""Accesso a Google (una tantum): apre il browser e salva i secret su GitHub.

Uso:
    python auth/google_login.py percorso/client_secret.json --repo Piopoc/google-tasks-todo-sync
"""
import argparse

from google_auth_oauthlib.flow import InstalledAppFlow

from _gh import set_secret

SCOPES = ["https://www.googleapis.com/auth/tasks"]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("client_secret", help="JSON scaricato da Google Cloud (client OAuth di tipo 'App desktop')")
    p.add_argument("--repo", required=True)
    args = p.parse_args()

    flow = InstalledAppFlow.from_client_secrets_file(args.client_secret, SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    if not creds.refresh_token:
        raise SystemExit("Google non ha restituito un refresh token: riprova (serve prompt=consent).")

    set_secret(args.repo, "GOOGLE_CLIENT_ID", creds.client_id)
    set_secret(args.repo, "GOOGLE_CLIENT_SECRET", creds.client_secret)
    set_secret(args.repo, "GOOGLE_REFRESH_TOKEN", creds.refresh_token)


if __name__ == "__main__":
    main()
