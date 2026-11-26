"""Pinecone epitaph store via the Sprites connector gateway.

Canonical inheritance uses exact record IDs (`life-0001`, ...) in a per-run namespace
`ashes-<run_uuid>`, never similarity ranking. Each record carries a fixed non-zero marker
vector (semantic search is not used) and metadata {schema_version, life, text, sha256,
status}. Exact reads use the fetch-by-ID route when the gateway exposes it; otherwise a
live-verified exact metadata filter, rejecting missing, duplicate or mismatched results.
"""
from __future__ import annotations

import re
import time
import urllib.parse
from typing import Dict, List, Optional, Sequence, Tuple

from .epitaph import epitaph_sha256
from .gateway import GatewayClient, GatewayError, with_retries

SCHEMA_VERSION = 1
INDEX_NAME_RE = r"[a-z0-9][a-z0-9-]{0,44}"
NAMESPACE_RE = re.compile(r"^ashes-[a-z0-9-]{4,64}$")
RECORD_ID_RE = re.compile(r"^life-[0-9]{4}$")


def pinecone_routes(index: str, allow_create: bool = False):
    """Route allowlist. Index creation is only allowed for the owner-approved smoke test,
    never on the agent's runtime path."""
    if not re.fullmatch(INDEX_NAME_RE, index):
        raise ValueError("bad index name")
    i = re.escape(index)
    routes = [
        ("GET", re.compile(rf"/indexes/{i}")),
        ("POST", re.compile(rf"/indexes/{i}/vectors/upsert")),
        ("POST", re.compile(rf"/indexes/{i}/query")),
        ("GET", re.compile(rf"/indexes/{i}/vectors/fetch")),
        ("POST", re.compile(rf"/indexes/{i}/describe_index_stats")),
    ]
    if allow_create:
        routes.append(("POST", re.compile(r"/indexes")))
    return routes


class MemoryError_(RuntimeError):
    pass


class MemoryConflict(MemoryError_):
    """An existing record differs from the frozen candidate. Halt; never overwrite."""


class MemoryVerificationError(MemoryError_):
    """Expected records missing, stale, duplicated or mismatched after bounded retries."""


def record_id(life: int) -> str:
    return f"life-{int(life):04d}"


def marker_vector(dimension: int) -> List[float]:
    v = [0.0] * dimension
    v[0] = 1.0
    return v


class EpitaphStore:
    def __init__(self, gateway: GatewayClient, index: str, dimension: int = 8,
                 read_mode: str = "fetch", sleep=time.sleep):
        if read_mode not in ("fetch", "filter"):
            raise ValueError("read_mode must be fetch or filter (similarity-only is not allowed)")
        self.gw = gateway
        self.index = index
        self.dimension = dimension
        self.read_mode = read_mode
        self.sleep = sleep

    # ---- index management ------------------------------------------------------------
    def describe_index(self) -> Optional[dict]:
        try:
            _, data = with_retries(lambda: self.gw.request("GET", f"/indexes/{self.index}"))
        except GatewayError as e:
            if e.status == 404:
                return None
            raise
        return data if isinstance(data, dict) else None

    def create_index(self, cloud: str = "aws", region: str = "us-east-1") -> dict:
        body = {"name": self.index, "dimension": self.dimension, "metric": "cosine",
                "spec": {"serverless": {"cloud": cloud, "region": region}}, "deletion_protection": "disabled"}
        _, data = self.gw.request("POST", "/indexes", body)
        return data if isinstance(data, dict) else {}

    def wait_ready(self, timeout: float = 120.0) -> dict:
        deadline = time.time() + timeout
        while True:
            d = self.describe_index()
            if d and isinstance(d.get("status"), dict) and d["status"].get("ready"):
                return d
            if time.time() > deadline:
                raise MemoryError_("index did not become ready")
            self.sleep(3)

    # ---- records -----------------------------------------------------------------------
    @staticmethod
    def _check_ns(namespace: str) -> None:
        if not NAMESPACE_RE.match(namespace):
            raise ValueError("bad namespace")

    def build_record(self, life: int, text: str, status: str) -> dict:
        if status not in ("ok", "empty"):
            raise ValueError("bad status")
        if status == "empty" and text:
            raise ValueError("empty epitaph must have empty text")
        return {
            "id": record_id(life),
            "values": marker_vector(self.dimension),
            "metadata": {"schema_version": SCHEMA_VERSION, "life": int(life), "text": text,
                         "sha256": epitaph_sha256(text), "status": status},
        }

    def upsert(self, namespace: str, record: dict) -> dict:
        self._check_ns(namespace)
        if not RECORD_ID_RE.match(record["id"]):
            raise ValueError("bad record id")
        _, data = with_retries(lambda: self.gw.request(
            "POST", f"/indexes/{self.index}/vectors/upsert", {"vectors": [record], "namespace": namespace}))
        count = data.get("upsertedCount") if isinstance(data, dict) else None
        if count not in (1, None):
            raise MemoryError_("unexpected upsert count")
        return {"upserted_count": count}

    def _fetch_ids(self, namespace: str, ids: Sequence[str]) -> Dict[str, dict]:
        q = urllib.parse.urlencode([("ids", i) for i in ids] + [("namespace", namespace)])
        _, data = with_retries(lambda: self.gw.request("GET", f"/indexes/{self.index}/vectors/fetch?{q}"))
        if not isinstance(data, dict) or not isinstance(data.get("vectors", {}), dict):
            raise MemoryVerificationError("malformed fetch response")
        if data.get("namespace", namespace) != namespace:
            raise MemoryVerificationError("fetch returned a different namespace")
        out = {}
        for vid, v in (data.get("vectors") or {}).items():
            if not isinstance(v, dict) or v.get("id", vid) != vid:
                raise MemoryVerificationError("malformed fetched vector")
            if isinstance(v.get("values"), list) and v["values"] and len(v["values"]) != self.dimension:
                raise MemoryVerificationError("fetched vector has the wrong dimension")
            out[vid] = v.get("metadata") or {}
        return out

    def _filter_one(self, namespace: str, life: int) -> Dict[str, dict]:
        body = {"namespace": namespace, "vector": marker_vector(self.dimension), "topK": 10,
                "filter": {"life": {"$eq": int(life)}}, "includeMetadata": True, "includeValues": False}
        _, data = with_retries(lambda: self.gw.request("POST", f"/indexes/{self.index}/query", body))
        if not isinstance(data, dict) or not isinstance(data.get("matches"), list):
            raise MemoryVerificationError("malformed query response")
        if data.get("namespace", namespace) != namespace:
            raise MemoryVerificationError("query returned a different namespace")
        matches = data["matches"]
        if len(matches) > 1:
            raise MemoryVerificationError("ambiguous filter result")
        return {m["id"]: (m.get("metadata") or {}) for m in matches if isinstance(m, dict) and "id" in m}

    def fetch_exact(self, namespace: str, lives: Sequence[int]) -> Dict[str, dict]:
        self._check_ns(namespace)
        ids = [record_id(n) for n in lives]
        if not ids:
            return {}
        if self.read_mode == "fetch":
            return self._fetch_ids(namespace, ids)
        out: Dict[str, dict] = {}
        for n in lives:
            got = self._filter_one(namespace, n)
            for k in got:
                if k != record_id(n):
                    raise MemoryVerificationError("filter returned an unexpected id")
            out.update(got)
        return out

    @staticmethod
    def check_metadata(meta: dict, life: int, expected_sha: Optional[str]) -> Tuple[str, str]:
        try:
            schema = int(float(meta.get("schema_version")))
            mlife = int(float(meta.get("life")))
        except (TypeError, ValueError):
            raise MemoryVerificationError("record metadata malformed")
        text = meta.get("text")
        status = meta.get("status")
        sha = meta.get("sha256")
        if schema != SCHEMA_VERSION or mlife != int(life) or not isinstance(text, str) \
                or status not in ("ok", "empty") or not isinstance(sha, str):
            raise MemoryVerificationError("record metadata malformed")
        if epitaph_sha256(text) != sha:
            raise MemoryVerificationError("record text does not match its own hash")
        if expected_sha is not None and sha != expected_sha:
            raise MemoryVerificationError("record hash differs from the frozen ledger hash")
        if status == "empty" and text:
            raise MemoryVerificationError("empty record carries text")
        return text, status

    def read_verified(self, namespace: str, expected: Sequence[Tuple[int, Optional[str]]],
                      attempts: int = 8, delay: float = 1.5) -> List[Tuple[int, str, str]]:
        """Return [(life, text, status)] for exactly the expected lives, in life order.

        Retries with backoff for eventual consistency; raises MemoryVerificationError if
        any expected record is missing or mismatched after the bounded wait.
        """
        lives = sorted(int(n) for n, _ in expected)
        exp = {int(n): sha for n, sha in expected}
        last_err: Optional[Exception] = None
        for i in range(attempts):
            try:
                got = self.fetch_exact(namespace, lives)
                extra = set(got) - {record_id(n) for n in lives}
                if extra:
                    raise MemoryVerificationError("unexpected records returned")
                missing = [n for n in lives if record_id(n) not in got]
                if missing:
                    raise MemoryVerificationError(f"missing records for lives {missing}")
                out = []
                for n in lives:
                    text, status = self.check_metadata(got[record_id(n)], n, exp[n])
                    out.append((n, text, status))
                return out
            except MemoryVerificationError as e:
                last_err = e
                if i < attempts - 1:
                    self.sleep(min(delay * (2 ** i), 10.0))
        raise MemoryVerificationError(str(last_err))

    def save_verified(self, namespace: str, life: int, text: str, status: str) -> dict:
        """Write-once save: idempotent for an identical record, halts on any difference."""
        record = self.build_record(life, text, status)
        sha = record["metadata"]["sha256"]
        existing = self.fetch_exact(namespace, [life]).get(record["id"])
        wrote = False
        if existing:
            try:
                etext, estatus = self.check_metadata(existing, life, sha)
            except MemoryVerificationError:
                raise MemoryConflict("an existing record for this life differs; refusing to overwrite")
            if etext != text or estatus != status:
                raise MemoryConflict("an existing record for this life differs; refusing to overwrite")
        else:
            self.upsert(namespace, record)
            wrote = True
        verified = self.read_verified(namespace, [(life, sha)])
        return {"record_id": record["id"], "sha256": sha, "wrote": wrote, "verified": verified[0][1] == text}
