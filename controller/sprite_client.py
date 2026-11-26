"""Adapter over the official `sprite` CLI (subprocess argument lists, never a shell).

Every command passes the organization and the exact dedicated Sprite name explicitly with
`-o/-s`, so nothing depends on a `.sprite` context file or a default target. The name must
match the ASHES allowlist pattern; restores are refused for any other target or for a
checkpoint other than the recorded baseline.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable, Iterable, List, Optional, Sequence

SPRITE_NAME_RE = re.compile(r"^ashes-world-[a-z0-9-]{3,40}$")
ORG_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
CHECKPOINT_RE = re.compile(r"^v[0-9]{1,6}$")
_CP_IN_TEXT = re.compile(r"\b(v[0-9]{1,6})\b")


class SpriteError(RuntimeError):
    def __init__(self, what: str, rc: Optional[int] = None, output: str = ""):
        self.what, self.rc, self.output = what, rc, output[-2000:]
        super().__init__(f"{what} (rc={rc})")


class TargetRefused(SpriteError):
    pass


@dataclass
class ExecResult:
    rc: int
    stdout: str
    stderr: str
    seconds: float


def default_cli() -> str:
    env = os.environ.get("ASHES_SPRITE_CLI")
    if env:
        return env
    found = shutil.which("sprite")
    if found:
        return found
    home = os.path.expanduser("~")
    for cand in (os.path.join(home, "bin", "sprite.exe"), os.path.join(home, ".local", "bin", "sprite")):
        if os.path.exists(cand):
            return cand
    return "sprite"


class SpriteCLI:
    def __init__(self, sprite_name: str, org: str, cli: Optional[str] = None):
        if not SPRITE_NAME_RE.match(sprite_name):
            raise TargetRefused(f"sprite name {sprite_name!r} is not an ASHES world sprite")
        if not ORG_RE.match(org):
            raise TargetRefused("bad org")
        self.name = sprite_name
        self.org = org
        self.cli = cli or default_cli()

    # ---- primitives ------------------------------------------------------------------
    def _base(self, *sub: str) -> List[str]:
        return [self.cli, *sub, "-o", self.org, "-s", self.name]

    def run(self, argv: Sequence[str], timeout: float = 120.0, check: bool = True) -> ExecResult:
        t0 = time.time()
        try:
            p = subprocess.run(list(argv), capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=timeout, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired as e:
            raise SpriteError(f"timeout running {argv[1] if len(argv) > 1 else argv[0]}", None,
                              (e.stdout or "") if isinstance(e.stdout, str) else "")
        res = ExecResult(p.returncode, p.stdout, p.stderr, time.time() - t0)
        if check and p.returncode != 0:
            raise SpriteError(f"{' '.join(argv[1:3])} failed", p.returncode, p.stdout + p.stderr)
        return res

    def exec(self, cmd: Sequence[str], timeout: float = 120.0, workdir: Optional[str] = None,
             check: bool = False) -> ExecResult:
        argv = self._base("exec")
        if workdir:
            argv += ["--dir", workdir]
        argv += ["--", *cmd]
        return self.run(argv, timeout=timeout, check=check)

    def exec_stream(self, cmd: Sequence[str], on_line: Callable[[str], None], timeout: float,
                    workdir: Optional[str] = None, should_stop: Callable[[], bool] = lambda: False) -> ExecResult:
        """Run one long-lived exec, delivering stdout lines as they arrive.

        Enforces a wall-clock watchdog and a stop callback (operator cancel). On either, the
        local CLI process is killed; the caller must then confirm the remote process is gone.
        """
        argv = self._base("exec")
        if workdir:
            argv += ["--dir", workdir]
        argv += ["--", *cmd]
        t0 = time.time()
        p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                             text=True, encoding="utf-8", errors="replace", bufsize=1)
        err_chunks: List[str] = []
        t_err = threading.Thread(target=lambda: err_chunks.append(p.stderr.read()), daemon=True)
        t_err.start()
        killed = {"why": None}

        def watchdog():
            while p.poll() is None:
                if time.time() - t0 > timeout:
                    killed["why"] = "watchdog"
                    p.kill()
                    return
                if should_stop():
                    killed["why"] = "cancel"
                    p.kill()
                    return
                time.sleep(0.5)
        t_wd = threading.Thread(target=watchdog, daemon=True)
        t_wd.start()
        out_lines: List[str] = []
        for line in p.stdout:
            line = line.rstrip("\r\n")
            out_lines.append(line)
            on_line(line)
        p.wait()
        t_err.join(timeout=5)
        res = ExecResult(p.returncode, "\n".join(out_lines[-50:]), "".join(err_chunks)[-4000:], time.time() - t0)
        if killed["why"]:
            raise SpriteError(f"exec stopped by {killed['why']}", p.returncode, res.stderr)
        return res

    # ---- identity ------------------------------------------------------------------------
    def list_names(self) -> List[str]:
        res = self.run([self.cli, "list", "-o", self.org, "--prefix", "ashes-world-"], timeout=60)
        return sorted(set(re.findall(r"\b(ashes-world-[a-z0-9-]{3,40})\b", res.stdout)))

    def info(self) -> str:
        return self.run([self.cli, "info", "-o", self.org, self.name], timeout=60).stdout

    def verify_target(self) -> dict:
        names = self.list_names()
        if self.name not in names:
            raise TargetRefused(f"sprite {self.name} not found in org {self.org}")
        return {"sprite": self.name, "org": self.org, "listed": True}

    # ---- checkpoints ---------------------------------------------------------------------
    def checkpoint_create(self, comment: str, timeout: float = 300.0) -> str:
        if not re.fullmatch(r"[A-Za-z0-9 _:.\-]{1,80}", comment):
            raise SpriteError("bad checkpoint comment")
        res = self.run(self._base("checkpoint", "create") + ["--comment", comment], timeout=timeout)
        ids = _CP_IN_TEXT.findall(res.stdout + res.stderr)
        if not ids:
            raise SpriteError("could not find checkpoint id in output", res.rc, res.stdout + res.stderr)
        return ids[-1]

    def checkpoint_list(self) -> str:
        return self.run(self._base("checkpoint", "list"), timeout=60).stdout

    def checkpoint_info(self, cp: str) -> str:
        if not CHECKPOINT_RE.match(cp):
            raise TargetRefused("bad checkpoint id")
        res = self.run(self._base("checkpoint", "info") + [cp], timeout=60)
        return res.stdout + res.stderr

    def verify_checkpoint(self, cp: str, expected_comment: Optional[str]) -> dict:
        info = self.checkpoint_info(cp)
        if cp not in info:
            raise TargetRefused(f"checkpoint {cp} not reported by sprite {self.name}")
        if expected_comment:
            m = re.search(r"(?im)^\s*Comment:\s*(.+?)\s*$", info)
            if not m or m.group(1) != expected_comment:
                raise TargetRefused(f"checkpoint {cp} comment does not exactly match {expected_comment!r}")
        return {"checkpoint": cp, "comment_ok": bool(expected_comment), "info_excerpt": info.strip()[:400]}

    def restore(self, cp: str, expected_cp: str, timeout: float = 300.0) -> ExecResult:
        if cp != expected_cp or not CHECKPOINT_RE.match(cp):
            raise TargetRefused(f"restore of {cp!r} refused; only the recorded baseline {expected_cp!r} is allowed")
        return self.run(self._base("restore") + [cp], timeout=timeout)

    def wait_until_ready(self, attempts: int = 30, delay: float = 3.0) -> float:
        t0 = time.time()
        for _ in range(attempts):
            try:
                r = self.exec(["true"], timeout=60)
                if r.rc == 0:
                    return time.time() - t0
            except SpriteError:
                pass
            time.sleep(delay)
        raise SpriteError("sprite did not become ready after restore")

    # ---- sessions / process fencing ---------------------------------------------------------
    def sessions_list(self) -> str:
        return self.run(self._base("sessions", "list"), timeout=60, check=False).stdout

    def runner_processes(self) -> List[str]:
        """PIDs of any ASHES runner processes inside the Sprite (authoritative remote check)."""
        r = self.exec(["pgrep", "-f", "[w]orker[.]runner"], timeout=60)  # bracket trick: never matches itself
        if r.rc == 1:
            return []
        if r.rc != 0:
            raise SpriteError("pgrep failed", r.rc, r.stdout + r.stderr)
        return [x for x in r.stdout.split() if x.isdigit()]

    def kill_runners(self) -> None:
        self.exec(["pkill", "-TERM", "-f", "[w]orker[.]runner"], timeout=60)

    def push_file(self, local: str, remote: str) -> None:
        # -p: the Windows CLI build mis-handles the remote dir check without it
        self.run(self._base("file", "push") + ["-p", local, remote], timeout=120)
