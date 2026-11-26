"""Gate 0: verify both official connectors from INSIDE the world Sprite.

    python scripts/preflight.py --model <ollama-cloud-model> [--create-index]

1. gateway discovery (GET /v1/gateway/list) and worker config,
2. one real Ollama Cloud inference through the gateway,
3. Pinecone: describe (or create, if approved) the index, upsert a smoke record in an
   isolated smoke namespace, verify an exact read (fetch-by-ID, else exact filter),
   confirm idempotent rewrite and refusal of a conflicting rewrite.
"""
from __future__ import annotations

import argparse
import secrets
import sys
from datetime import datetime, timezone

from common import APP_DIR, CONFIG_PATH, WORLD_DIR, Evidence, events, load_local, save_local

from controller.sprite_client import SpriteCLI


def runner(*args):
    return ["python3", "-m", "worker.runner", "--world", WORLD_DIR, "--config", CONFIG_PATH, *args]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--create-index", action="store_true")
    ap.add_argument("--skip-model", action="store_true")
    ap.add_argument("--think", default=None, help="per-model Ollama think setting, e.g. low for gpt-oss")
    ap.add_argument("--num-predict", type=int, default=None)
    a = ap.parse_args()
    local = load_local()
    cli = SpriteCLI(local["sprite_name"], local["org"])
    ev = Evidence("preflight")

    extra = (["--think", a.think] if a.think else []) + (["--num-predict", str(a.num_predict)] if a.num_predict else [])
    r = cli.exec(runner("configure", "--model", a.model, "--index", "ashes-memory", "--dimension", "8", *extra),
                 workdir=APP_DIR, timeout=120)
    ev.step("Discover connector gateways from inside the sprite", runner("configure", "--model", a.model), r)
    conf = [e for e in events(r.stdout) if e["type"] == "configured"]
    if not conf:
        print("configure failed", file=sys.stderr)
        return 1
    providers = conf[-1]["data"]["providers"]
    print("providers visible to the sprite:", providers)
    ok = True
    if not a.skip_model:
        if "ollama" not in providers:
            print("Ollama connector not visible to this sprite", file=sys.stderr)
            ok = False
        else:
            r = cli.exec(runner("smoke-model", "--max-calls", "2"), workdir=APP_DIR, timeout=300)
            ev.step("T20: real inference through the Ollama connector (from the sprite)", runner("smoke-model"), r)
            sm = [e for e in events(r.stdout) if e["type"] == "smoke_model"]
            d = sm[-1]["data"] if sm else {}
            # verified = real reply through the gateway AND it passed strict local JSON action validation
            model_ok = bool(d.get("ok")) and isinstance(d.get("parsed"), dict) and "invalid" not in d["parsed"]
            ok &= model_ok
            print("smoke-model:", d or r.stdout[-500:])
            vm = set(local.get("verified_models") or [])
            (vm.add if model_ok else vm.discard)(a.model)
            local["verified_models"] = sorted(vm)
    if "pinecone" not in providers:
        print("Pinecone connector not visible to this sprite", file=sys.stderr)
        ok = False
    else:
        ns = f"ashes-smoke-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(2)}"
        args = ["smoke-memory", "--namespace", ns, "--save-mode"] + (["--create-index"] if a.create_index else [])
        r = cli.exec(runner(*args), workdir=APP_DIR, timeout=400)
        ev.step("T21: real upsert + exact read-back through the Pinecone connector", runner(*args), r)
        smm = [e for e in events(r.stdout) if e["type"] == "smoke_memory"]
        ok &= bool(smm and smm[-1]["data"].get("ok"))
        print("smoke-memory:", smm[-1]["data"] if smm else r.stdout[-500:])
        if smm and smm[-1]["data"].get("ok"):
            local["pinecone_read_mode"] = smm[-1]["data"]["read_mode"]
    local["model"] = a.model
    local["gate0_passed"] = bool(ok)
    save_local(local)
    print(("GATE 0 PASSED" if ok else "GATE 0 NOT PASSED") + f"; evidence: {ev.path}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
