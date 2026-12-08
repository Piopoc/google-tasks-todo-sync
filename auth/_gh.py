"""Salva un valore come secret della repo GitHub usando la CLI `gh`.

Il valore passa da stdin: non finisce né nel terminale né nella cronologia della shell.
"""
import subprocess


def set_secret(repo: str, name: str, value: str) -> None:
    subprocess.run(["gh", "secret", "set", name, "--repo", repo], input=value, text=True, check=True)
    print(f"  ✓ secret {name} salvato su {repo}")
