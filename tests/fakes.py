"""Test doubles. LABELLED TEST-ONLY: deterministic mock model actions and an in-memory
Pinecone stand-in. Never used by the live runner or controller code paths."""
from __future__ import annotations

import json
import urllib.parse
from typing import Callable, Dict, List, Optional

from worker.gateway import GatewayError


class ScriptedModel:
    """Mock model: returns scripted replies and records every outgoing message array."""

    def __init__(self, replies: List[str], budget, model="mock-model"):
        self.replies = list(replies)
        self.budget = budget
        self.model = model
        self.calls: List[List[dict]] = []
        self.last_meta = {}
        self.fail_with: Optional[GatewayError] = None

    def chat(self, messages, gameplay=True):
        from worker.model import BudgetExhausted
        if gameplay and not self.budget.can_play():
            raise BudgetExhausted("no gameplay budget")
        self.budget.charge()
        self.calls.append(json.loads(json.dumps(messages)))
        if self.fail_with:
            raise self.fail_with
        if not self.replies:
            raise AssertionError("scripted model ran out of replies")
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class FakePineconeGateway:
    """In-memory imitation of the gateway routes used by EpitaphStore (fetch + filter)."""

    def __init__(self, index="ashes-memory", dimension=8, fetch_supported=True, lag_reads=0):
        self.index = index
        self.dimension = dimension
        self.ns: Dict[str, Dict[str, dict]] = {}
        self.fetch_supported = fetch_supported
        self.lag_reads = lag_reads
        self.requests: List[tuple] = []
        self.fail_next: List[GatewayError] = []

    def request(self, method, path, body=None):
        self.requests.append((method, path, body))
        if self.fail_next:
            raise self.fail_next.pop(0)
        route, _, query = path.partition("?")
        if method == "GET" and route == f"/indexes/{self.index}":
            return 200, {"name": self.index, "dimension": self.dimension, "metric": "cosine",
                         "status": {"ready": True, "state": "Ready"}}
        if method == "POST" and route == f"/indexes/{self.index}/vectors/upsert":
            ns = self.ns.setdefault(body["namespace"], {})
            for v in body["vectors"]:
                assert len(v["values"]) == self.dimension
                ns[v["id"]] = json.loads(json.dumps(v))
            return 200, {"upsertedCount": len(body["vectors"])}
        if method == "GET" and route == f"/indexes/{self.index}/vectors/fetch":
            if not self.fetch_supported:
                raise GatewayError("http", 404, "not found")
            if self.lag_reads > 0:
                self.lag_reads -= 1
                q = urllib.parse.parse_qs(query)
                return 200, {"vectors": {}, "namespace": q["namespace"][0]}
            q = urllib.parse.parse_qs(query)
            ns = self.ns.get(q["namespace"][0], {})
            return 200, {"namespace": q["namespace"][0],
                         "vectors": {i: ns[i] for i in q["ids"] if i in ns}}
        if method == "POST" and route == f"/indexes/{self.index}/query":
            ns = self.ns.get(body["namespace"], {})
            flt = body.get("filter", {})
            life = flt.get("life", {}).get("$eq")
            matches = [{"id": k, "score": 1.0, "metadata": v["metadata"]} for k, v in sorted(ns.items())
                       if life is None or v["metadata"].get("life") == life]
            return 200, {"namespace": body["namespace"], "matches": matches[: body.get("topK", 10)]}
        raise GatewayError("http", 404, "no such route in fake")
