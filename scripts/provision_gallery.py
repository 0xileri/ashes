"""Install the public ASHES gallery (read-only archive of recorded runs) on its own Sprite.

The gallery Sprite is a separate machine from the agent's world (`ashes-world-*`). It is never
restored, holds no Sprites API token and no world configuration, and runs only
`python -m controller.app --archive`. This script:
- never runs `sprite restore` or `sprite checkpoint`, and refuses any command naming `ashes-world-*`;
- never writes .ashes/local.json (it records the gallery's name, org and URL in .ashes/gallery.json);
- installs only an allowlisted payload: controller code without the Sprite CLI adapter or the
  controller lock (so nothing on the gallery can restore a Sprite), scripts/import_runs.py,
  the sanitized exports in docs/evidence/runs/*.json, and tests/test_archive.py;
- never makes the URL public itself: it prints that command for you to run.

    python scripts/provision_gallery.py --org <org> --print-only        # show every command, run nothing
    python scripts/provision_gallery.py --org <org> --create            # create + install + print the rest
    python scripts/provision_gallery.py --org <org> --install-only      # (re)install the app and runs only
    python scripts/provision_gallery.py --org <org> --apply-service     # install + create the HTTP service

Options: --name ashes-gallery-<suffix> (default: the name in .ashes/gallery.json, else a new one).

The commands it runs or prints (deploy steps; <org> is your Sprites org):

    # 1. create a dedicated gallery Sprite (only with --create)
    sprite create -o <org> --skip-console --label ashes-gallery ashes-gallery-<suffix>
    sprite info -o <org> ashes-gallery-<suffix>           # note the HTTPS URL; it is still private

    # 2. install the app + exported runs into /home/sprite/ashes/app, then build the gallery DB
    sprite exec -o <org> -s ashes-gallery-<suffix> -- mkdir -p /home/sprite/ashes/data
    sprite exec -o <org> -s ashes-gallery-<suffix> --dir /home/sprite/ashes/app -- \\
      python3 scripts/import_runs.py --db /home/sprite/ashes/data/gallery.db --force

    # 3. HTTP service on port 8080, so the URL wakes the Sprite and starts the server
    #    (run with --apply-service; otherwise printed). --cmd is the binary, flags go in --args.
    sprite exec -o <org> -s ashes-gallery-<suffix> -- \\
      sprite-env services create gallery \\
        --cmd python3 \\
        --args "-m,controller.app,--archive,--host,0.0.0.0,--port,8080,--db,/home/sprite/ashes/data/gallery.db" \\
        --dir /home/sprite/ashes/app \\
        --http-port 8080

    # 4. only now, and only for this gallery Sprite, make the URL public (printed, never run here)
    sprite config update -o <org> -s ashes-gallery-<suffix> --url-auth public
    sprite info -o <org> ashes-gallery-<suffix>

    # 5. in a logged-out (private) browser window open https://<url>/?run=0c01993d&replay=1 and check:
    #    no login wall, replay starts, no owner controls, no #op= in the address bar.

    # take the site down later:
    sprite config update -o <org> -s ashes-gallery-<suffix> --url-auth sprite

If anything already listens on 8080 inside the gallery Sprite, stop it before step 3.
Standard library only; subprocess argument lists, never a shell.
"""
from __future__ import annotations

import argparse
import json
import re
import secrets
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from controller.sprite_client import default_cli  # noqa: E402  (CLI path lookup only; no SpriteCLI)

GALLERY_NAME_RE = re.compile(r"^ashes-gallery-[a-z0-9-]{3,40}$")
ORG_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
GALLERY_JSON = ROOT / ".ashes" / "gallery.json"
APP = "/home/sprite/ashes/app"
DATA = "/home/sprite/ashes/data"
DB = f"{DATA}/gallery.db"
REMOTE_TAR = "/home/sprite/ashes/gallery-app.tar.gz"
SERVICE_ARGS = f"-m,controller.app,--archive,--host,0.0.0.0,--port,8080,--db,{DB}"
URL_RE = re.compile(r"https://[a-z0-9-]+\.sprites\.app")

# the payload, by allowlist; nothing else is ever packed
PAYLOAD_FILES = ["controller/__init__.py", "controller/app.py", "controller/orchestrator.py", "controller/store.py",
                 "scripts/import_runs.py", "tests/__init__.py", "tests/test_archive.py"]
PAYLOAD_GLOBS = ["controller/static/*.html", "controller/static/*.css", "controller/static/*.js",
                 "docs/evidence/runs/*.json"]
FORBIDDEN_PAYLOAD = re.compile(r"(^|/)(\.ashes|\.env|\.sprite|worker|scenarios)(/|$)|local\.json$|worker\.json$"
                               r"|sprites\.json$|\.db$|sprite_client\.py$|lock\.py$")
FORBIDDEN_SUBCOMMANDS = {"restore", "checkpoint", "destroy", "delete"}


class Refused(RuntimeError):
    pass


def validate_name(name: str) -> str:
    if not GALLERY_NAME_RE.match(name or ""):
        raise Refused(f"gallery Sprite name must match {GALLERY_NAME_RE.pattern} (never ashes-world-*)")
    return name


def validate_org(org: str) -> str:
    if not ORG_RE.match(org or ""):
        raise Refused("bad org")
    return org


def payload_names(root: Path = ROOT) -> List[str]:
    names = [n for n in PAYLOAD_FILES if (root / n).is_file()]
    for g in PAYLOAD_GLOBS:
        names += sorted(p.relative_to(root).as_posix() for p in root.glob(g) if p.is_file())
    check_payload(names)
    return names


def check_payload(names: Sequence[str]) -> None:
    for n in names:
        if FORBIDDEN_PAYLOAD.search(n):
            raise Refused(f"refusing to pack {n}")


def build_payload(root: Path = ROOT) -> Path:
    out = Path(tempfile.mkdtemp(prefix="ashes-gallery-")) / "gallery-app.tar.gz"
    with tarfile.open(out, "w:gz") as tar:
        for n in payload_names(root):
            tar.add(root / n, arcname=n)
    return out


def commands(cli: str, org: str, name: str, local_tar: str = "<payload.tar.gz>") -> Dict[str, List[str]]:
    """Every command this script may run (or print), as argument lists."""
    validate_org(org)
    validate_name(name)
    s = ["-o", org, "-s", name]
    return {
        "create": [cli, "create", "-o", org, "--skip-console", "--label", "ashes-gallery", name],
        "info": [cli, "info", "-o", org, name],
        "clean": [cli, "exec", *s, "--", "rm", "-rf", APP],
        "mkdir": [cli, "exec", *s, "--", "mkdir", "-p", APP, DATA],
        "push": [cli, "file", "push", *s, "-p", local_tar, REMOTE_TAR],
        "extract": [cli, "exec", *s, "--", "tar", "-xzf", REMOTE_TAR, "-C", APP],
        "rm_tar": [cli, "exec", *s, "--", "rm", "-f", REMOTE_TAR],
        "import": [cli, "exec", *s, "--dir", APP, "--", "python3", "scripts/import_runs.py", "--db", DB, "--force"],
        "test": [cli, "exec", *s, "--dir", APP, "--", "python3", "-m", "unittest", "tests.test_archive"],
        "service": [cli, "exec", *s, "--", "sprite-env", "services", "create", "gallery", "--cmd", "python3",
                    "--args", SERVICE_ARGS, "--dir", APP, "--http-port", "8080"],
        "url_public": [cli, "config", "update", *s, "--url-auth", "public"],
        "url_private": [cli, "config", "update", *s, "--url-auth", "sprite"],
    }


def assert_safe(argv: Sequence[str]) -> None:
    """Refuse anything that could restore/checkpoint a Sprite or touch the world Sprite."""
    if len(argv) > 1 and argv[1] in FORBIDDEN_SUBCOMMANDS:
        raise Refused(f"refusing `sprite {argv[1]}` from the gallery installer")
    if any("ashes-world-" in a for a in argv):
        raise Refused("refusing a command that names an ashes-world-* Sprite")


def show(argv: Sequence[str]) -> str:
    return " ".join(f'"{a}"' if (" " in a or "," in a) else a for a in argv)


def run(argv: Sequence[str], timeout: float = 300.0) -> subprocess.CompletedProcess:
    assert_safe(argv)
    print(f"$ {show(argv)}", flush=True)
    p = subprocess.run(list(argv), capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, stdin=subprocess.DEVNULL)
    out = (p.stdout + p.stderr).strip()
    if out:
        print(out[-3000:], flush=True)
    if p.returncode != 0:
        raise Refused(f"command failed (exit {p.returncode}): {show(argv[:3])}")
    return p


def load_gallery() -> dict:
    if GALLERY_JSON.exists():
        return json.loads(GALLERY_JSON.read_text(encoding="utf-8"))
    return {}


def save_gallery(d: dict) -> None:
    """Records name/org/url only (never tokens). Never touches .ashes/local.json."""
    GALLERY_JSON.parent.mkdir(parents=True, exist_ok=True)
    GALLERY_JSON.write_text(json.dumps({k: d.get(k) for k in ("name", "org", "url")}, indent=2, sort_keys=True),
                            encoding="utf-8")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Install the read-only ASHES gallery on its own Sprite.")
    ap.add_argument("--org", required=True)
    ap.add_argument("--name", default=None, help="ashes-gallery-<suffix> (default: .ashes/gallery.json or new)")
    ap.add_argument("--create", action="store_true", help="create the gallery Sprite first")
    ap.add_argument("--install-only", action="store_true", help="only (re)install the app and rebuild the DB")
    ap.add_argument("--apply-service", action="store_true", help="also create the HTTP service on port 8080")
    ap.add_argument("--print-only", action="store_true", help="print every command; run nothing")
    a = ap.parse_args(argv)
    try:
        if a.install_only and (a.create or a.apply_service):
            raise Refused("--install-only cannot be combined with --create or --apply-service")
        known = load_gallery()
        if not (a.create or a.print_only or a.name or known.get("name")):
            raise Refused("no gallery Sprite recorded in .ashes/gallery.json: pass --name, or --create to make one")
        name = validate_name(a.name or known.get("name") or f"ashes-gallery-{secrets.token_hex(3)}")
        org = validate_org(a.org)
        cmds = commands(default_cli(), org, name)
        for c in cmds.values():  # every command is checked up front, not only the ones that run
            assert_safe(c)
        install = ["clean", "mkdir", "push", "extract", "rm_tar", "import", "test"]
        if a.print_only:
            print(f"# gallery Sprite: {name} (org {org}); payload: {len(payload_names())} allowlisted files")
            for k in (["create", "info"] if a.create else []) + install:
                print(show(cmds[k]))
        else:
            if a.create:
                run(cmds["create"])
            payload = build_payload()
            cmds = commands(default_cli(), org, name, str(payload))
            for k in install:
                run(cmds[k])
            if a.apply_service:
                run(cmds["service"])
            info = run(cmds["info"], timeout=60)
            m = URL_RE.search(info.stdout or "")
            save_gallery({"name": name, "org": org, "url": m.group(0) if m else known.get("url")})
        print("\n# remaining steps (run them yourself when ready):")
        if not a.apply_service:
            print(show(cmds["service"]))
        print(show(cmds["url_public"]) + "    # make ONLY this gallery Sprite public")
        print(show(cmds["info"]))
        print("# then open https://<url>/?run=0c01993d&replay=1 in a logged-out window")
        print("# take it down later: " + show(cmds["url_private"]))
        return 0
    except Refused as e:
        print(f"provision_gallery: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
