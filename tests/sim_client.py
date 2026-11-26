"""LOCAL SIMULATOR — TEST ONLY. Never used for a live run or for demo evidence.

Imitates the subset of the Sprite CLI that the orchestrator uses: exec of the runner
(in-process, with a scripted mock model and an in-memory Pinecone stand-in), a
"checkpoint restore" that rebuilds the world directory from the manifest, and process
listing for worker fencing. It exists so the controller state machine can be tested
without network access or cost.
"""
from __future__ import annotations

import argparse
import io
import json
import shutil
import tempfile
from pathlib import Path
from typing import Dict, List, Optional

from controller.sprite_client import ExecResult, SpriteError, TargetRefused
from tests.fakes import FakePineconeGateway, ScriptedModel
from worker import runner
from worker.filesystem import WorldFS
from worker.memory import EpitaphStore
from worker.model import Budget
from worker.scenario import load_scenario


class LocalSimClient:
    def __init__(self, scripts_by_life: Dict[int, List[str]], baseline_id: str = "v1", name="ashes-world-sim"):
        self.scripts = scripts_by_life
        self.name = name
        self.baseline_id = baseline_id
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "world"
        self.scenario = load_scenario()
        WorldFS(self.root, self.scenario).initialize()
        self.gw = FakePineconeGateway()
        self.store = EpitaphStore(self.gw, "ashes-memory", 8, read_mode="fetch", sleep=lambda s: None)
        self.restores: List[str] = []
        self.fail_restore = False
        self.restore_leaves_sentinel = False
        self.phantom_runner = False
        self.models: Dict[int, ScriptedModel] = {}
        self.killed = 0
        self.exec_log: List[List[str]] = []

    def close(self):
        self._tmp.cleanup()

    @property
    def digest(self) -> str:
        return WorldFS(self.root, self.scenario).verify_baseline()["fixture_digest"]

    # identity ----------------------------------------------------------------------
    def verify_target(self):
        return {"sprite": self.name, "org": "sim", "listed": True}

    def verify_checkpoint(self, cp, expected_comment):
        if cp != self.baseline_id:
            raise TargetRefused("unknown checkpoint")
        return {"checkpoint": cp, "comment_ok": True, "info_excerpt": "simulated"}

    # processes -----------------------------------------------------------------------
    def runner_processes(self):
        return ["4242"] if self.phantom_runner else []

    def kill_runners(self):
        self.killed += 1

    # exec ----------------------------------------------------------------------------
    def _run_runner(self, cmd: List[str]) -> ExecResult:
        self.exec_log.append(list(cmd))
        i = cmd.index("worker.runner")
        rest = cmd[i + 1:]
        # drop --world/--config pairs: the sim decides paths
        clean = []
        skip = False
        for j, tok in enumerate(rest):
            if skip:
                skip = False
                continue
            if tok in ("--world", "--config"):
                skip = True
                continue
            clean.append(tok)
        out = io.StringIO()
        sub = clean[0]
        if sub == "verify-world":
            ns = argparse.Namespace(sentinels=clean[clean.index("--sentinels") + 1] if "--sentinels" in clean else "")
            fs = WorldFS(self.root, self.scenario)
            rep = fs.verify_baseline([n for n in ns.sentinels.split(",") if n])
            runner.Emitter(out=out).emit("world_verified", **rep)
            return ExecResult(0 if rep["clean"] else 13, out.getvalue(), "", 0.0)
        parser = runner.build_parser()
        args = parser.parse_args(["--world", str(self.root), *clean])
        if hasattr(args, "expected_json"):
            args.expected = json.loads(args.expected_json)
        if hasattr(args, "forbidden_tags"):
            args.forbidden_tags = [t for t in args.forbidden_tags.split(",") if t]
        em = runner.Emitter(args.run_id, getattr(args, "life", 0), getattr(args, "lease", ""), out=out)
        if sub == "play":
            budget = Budget(args.max_calls, reserve=1)
            model = ScriptedModel(list(self.scripts.get(args.life, [])), budget)
            self.models[args.life] = model
            code = runner.play_life(args, {}, em, model=model, store=self.store,
                                    fs=WorldFS(self.root, self.scenario))
        elif sub == "save-epitaph":
            code = runner.cmd_save_epitaph(args, {}, em, store=self.store)
        else:
            raise SpriteError("unsupported sim command")
        return ExecResult(code, out.getvalue(), "", 0.0)

    def exec(self, cmd, timeout=120, workdir=None, check=False):
        if cmd == ["true"]:
            return ExecResult(0, "", "", 0.0)
        return self._run_runner(list(cmd))

    def exec_stream(self, cmd, on_line, timeout, workdir=None, should_stop=lambda: False):
        res = self._run_runner(list(cmd))
        for line in res.stdout.splitlines():
            on_line(line)
            if should_stop():
                raise SpriteError("exec stopped by cancel")
        return res

    # checkpoint ------------------------------------------------------------------------
    def restore(self, cp, expected_cp):
        if cp != expected_cp:
            raise TargetRefused("restore refused")
        if self.fail_restore:
            raise SpriteError("simulated restore failure", 1)
        self.restores.append(cp)
        keep = None
        if self.restore_leaves_sentinel:
            keep = sorted((self.root / "state").glob("sentinel-*"))
            keep = [(p.name, p.read_text()) for p in keep]
        shutil.rmtree(self.root)
        WorldFS(self.root, self.scenario).initialize()
        for name, text in keep or []:
            (self.root / "state" / name).write_text(text)
        return ExecResult(0, f"Restored to {cp} (simulated)", "", 0.0)

    def wait_until_ready(self, attempts=30, delay=3.0):
        return 0.0
