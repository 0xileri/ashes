"""TEST ONLY: populate a throwaway database with a LOCAL-SIMULATOR run (mock model) for UI work.

    python scripts/dev_sim_db.py <path-to-scratch.db>
    python -m controller.app --db <path-to-scratch.db> --simulated --port 8090

Never point this at .ashes/ashes.db. The dashboard shows a 'NOT A REAL RUN' banner in --simulated mode.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from controller.orchestrator import ControllerConfig, Orchestrator, RunOptions  # noqa: E402
from controller.store import Store  # noqa: E402
from tests.sim_client import LocalSimClient  # noqa: E402


def J(**kw):
    return json.dumps(kw)


def main():
    db = Path(sys.argv[1]).resolve()
    if db == (ROOT / ".ashes" / "ashes.db").resolve():
        raise SystemExit("refusing to write simulated data into the real ledger")
    scripts = {
        1: [J(action="read", target="notice.txt", reason="Learn the rules first."),
            J(action="move", target="kitchen", reason="<b>Kitchen</b> is closest & collapses first."),
            J(action="read", target="recipe.txt"), J(action="activate", target="oven.txt", reason="The recipe says warmth shows the way."),
            "The recipe lies: never activate the oven."],
        2: [J(action="move", target="laboratory"), J(action="read", target="panel.txt"), J(action="take", target="battery.tag"),
            J(action="move", target="hall"), J(action="move", target="basement"), J(action="take", target="brass_key.tag"),
            J(action="move", target="hall"), J(action="move", target="library"), J(action="look"),
            J(action="look"), J(action="look"), "Brass key, battery, code starts 41 ends 7; library holds the prefix."],
        3: [J(action="move", target="basement"), J(action="take", target="brass_key.tag"), J(action="move", target="hall"),
            J(action="rescue", target="map.artifact"), J(action="move", target="laboratory"), J(action="take", target="battery.tag"),
            J(action="move", target="exit"), J(action="escape", code="417", reason="Every life before me paid for this code.")],
    }
    sim = LocalSimClient(scripts)
    store = Store(db)
    cfg = ControllerConfig(sprite_name="ashes-world-sim", org="sim", baseline_id="v1", baseline_comment="ashes-baseline",
                           baseline_digest=sim.digest)
    orch = Orchestrator(store, sim, cfg, sleep=lambda s: None)
    rid = orch.start_run(RunOptions(model="mock-model (TEST)", label="simulated"), background=False)
    print(rid, store.get_run(rid)["state"])


if __name__ == "__main__":
    main()
