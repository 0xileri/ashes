"""Shared helpers for operator scripts: local private config and evidence capture.

Private configuration (sprite name, org, baseline checkpoint) lives in `.ashes/local.json`,
which is gitignored. Evidence files under docs/evidence/ are sanitized: no tokens, no
connection IDs, no account email.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LOCAL = ROOT / ".ashes" / "local.json"
EVIDENCE = ROOT / "docs" / "evidence"
APP_DIR = "/home/sprite/ashes/app"
WORLD_DIR = "/home/sprite/ashes/world"
CONFIG_PATH = "/home/sprite/ashes/config/worker.json"
EVENT_PREFIX = "@@ASHES@@ "

_REDACT = [
    (re.compile(r"https://api\.sprites\.dev/v1/gateway/([a-z0-9_-]+)/[^\s\"',}]+"), r"https://api.sprites.dev/v1/gateway/\1/<connection-id>"),
    (re.compile(r"/connectors/[A-Za-z0-9_-]{10,}"), "/connectors/<connection-id>"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "<email>"),
    (re.compile(r"(?i)(bearer|token)[\s:=]+[A-Za-z0-9._/-]{12,}"), r"\1 <redacted>"),
    (re.compile(r"https://[a-z0-9-]+-[a-z0-9]+\.sprites\.app"), "https://<sprite-url>"),
]


def redact(text: str) -> str:
    for pat, rep in _REDACT:
        text = pat.sub(rep, text)
    return text


def load_local() -> dict:
    if LOCAL.exists():
        return json.loads(LOCAL.read_text(encoding="utf-8"))
    return {}


def save_local(d: dict) -> None:
    LOCAL.parent.mkdir(parents=True, exist_ok=True)
    LOCAL.write_text(json.dumps(d, indent=2, sort_keys=True), encoding="utf-8")


def ts() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def events(stdout: str) -> list:
    out = []
    for line in stdout.splitlines():
        if line.startswith(EVENT_PREFIX):
            try:
                out.append(json.loads(line[len(EVENT_PREFIX):]))
            except json.JSONDecodeError:
                pass
    return out


class Evidence:
    """Append-only sanitized transcript of one script run."""

    def __init__(self, name: str):
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.path = EVIDENCE / f"{stamp}-{name}.md"
        self.lines = [f"# {name}", "", f"Captured {ts()} by scripts/{name}.py. Sanitized: connection IDs, "
                      "tokens, sprite URL and account email are redacted.", ""]

    def step(self, title: str, cmd=None, result=None, note: str = "") -> None:
        self.lines.append(f"## {title}")
        self.lines.append(f"_at {ts()}_")
        if cmd:
            shown = " ".join(c if len(c) < 200 else c[:60] + "…" for c in cmd)
            self.lines += ["", "```text", "$ " + redact(shown), "```"]
        if result is not None:
            body = getattr(result, "stdout", "") + (("\n[stderr]\n" + result.stderr) if getattr(result, "stderr", "") else "")
            rc = getattr(result, "rc", None)
            self.lines += ["", f"exit code: {rc}", "", "```text", redact(body.strip())[-6000:], "```"]
        if note:
            self.lines += ["", note]
        self.lines.append("")
        self.flush()

    def flush(self) -> None:
        self.path.write_text("\n".join(self.lines) + "\n", encoding="utf-8")
