"""Ollama Cloud adapter via the Sprites connector gateway.

Uses the native /api/chat route with "stream": false, which the gateway documents as
returning one buffered JSON response. Ollama Cloud does not support structured outputs,
so no `format` parameter is sent; the runner validates replies locally. Every HTTP
attempt, including failures, retries and repairs, is charged to the run budget before
it is sent.
"""
from __future__ import annotations

import re
from typing import List, Optional

from .gateway import GatewayClient, GatewayError, with_retries

OLLAMA_ROUTES = [("POST", re.compile(r"/api/chat")), ("GET", re.compile(r"/api/tags"))]
MAX_CONTENT_CHARS = 4096


class BudgetExhausted(RuntimeError):
    pass


class Budget:
    """Model-request ceiling shared by gameplay and epitaph calls within one worker process."""

    def __init__(self, max_calls: int, reserve: int = 1):
        self.max_calls = max(0, int(max_calls))
        self.reserve = max(0, int(reserve))
        self.used = 0

    @property
    def remaining(self) -> int:
        return self.max_calls - self.used

    def can_play(self) -> bool:
        """Gameplay calls must leave the reserved capacity for a final epitaph."""
        return self.remaining > self.reserve

    def charge(self) -> None:
        if self.used >= self.max_calls:
            raise BudgetExhausted("model request ceiling reached")
        self.used += 1


class ModelClient:
    def __init__(self, gateway: GatewayClient, model: str, budget: Budget, temperature: float = 0.6,
                 num_predict: int = 400, think: Optional[bool] = False, retries: int = 3):
        self.gateway = gateway
        self.model = model
        self.budget = budget
        self.temperature = temperature
        self.num_predict = num_predict
        self.think = think
        self.retries = retries
        self.last_meta: dict = {}

    def chat(self, messages: List[dict], gameplay: bool = True) -> str:
        if gameplay and not self.budget.can_play():
            raise BudgetExhausted("no gameplay budget left beyond the epitaph reserve")
        body = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": self.temperature, "num_predict": self.num_predict},
        }
        if self.think is not None:
            body["think"] = self.think

        def attempt_charge(i: int) -> None:
            if gameplay and i > 0 and not self.budget.can_play():
                raise BudgetExhausted("budget exhausted during retries")
            self.budget.charge()

        status, data = with_retries(lambda: self.gateway.request("POST", "/api/chat", body),
                                    attempts=self.retries, on_attempt=attempt_charge)
        if not isinstance(data, dict):
            raise GatewayError("bad_response", status, "chat response is not an object")
        msg = data.get("message")
        if not isinstance(msg, dict) or not isinstance(msg.get("content"), str):
            raise GatewayError("bad_response", status, "chat response has no message content")
        self.last_meta = {
            "model": str(data.get("model", ""))[:80],
            "eval_count": data.get("eval_count") if isinstance(data.get("eval_count"), int) else None,
            "prompt_eval_count": data.get("prompt_eval_count") if isinstance(data.get("prompt_eval_count"), int) else None,
            "done_reason": str(data.get("done_reason", ""))[:40],
        }
        return msg["content"][:MAX_CONTENT_CHARS]
