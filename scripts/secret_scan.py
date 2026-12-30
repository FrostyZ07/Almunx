"""Block a commit if a staged file contains a secret.

Two checks: known key shapes, and the real values in the local .env file.
The second catches secrets with no recognisable shape, such as the MCP link.
Only file names and line numbers are printed, never the secret.
"""

import re
import subprocess
import sys
from pathlib import Path

PATTERNS = {
    "Google API key": re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),
    "Alumnx MCP link": re.compile(r"api\.alumnx\.com/mcp/(?!x+\b)[^\s\"'<>)]{6,}"),
    "Postgres URL with password": re.compile(r"postgres(?:ql)?://[^\s:/@]+:[^\s@]+@"),
    "Private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}
SECRET_NAMES = re.compile(r"(_KEY|_URL|_PASSCODE|_SECRET|_TOKEN)$")


def env_secrets(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    found = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        name, separator, value = line.partition("=")
        name, value = name.strip(), value.strip().strip("\"'")
        if separator and SECRET_NAMES.search(name) and len(value) >= 6:
            found[name] = value
    return found


def find_secrets(text: str, known: dict[str, str]) -> list[tuple[int, str]]:
    hits = []
    for number, line in enumerate(text.splitlines(), 1):
        hits += [(number, label) for label, pattern in PATTERNS.items() if pattern.search(line)]
        hits += [(number, f"value of {name}") for name, value in known.items() if value in line]
    return hits


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def main() -> int:
    root = Path(git("rev-parse", "--show-toplevel").decode().strip())
    known = env_secrets(root / ".env")
    names = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").decode().split("\0")
    failed = False
    for name in filter(None, names):
        if Path(name).name.startswith(".env") and Path(name).name != ".env.example":
            print(f"BLOCKED {name}: env files must not be committed")
            failed = True
            continue
        text = git("show", f":{name}").decode("utf-8", errors="replace")
        for number, label in find_secrets(text, known):
            print(f"BLOCKED {name}:{number}: {label}")
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
