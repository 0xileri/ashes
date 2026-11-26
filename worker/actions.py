"""Strict parsing and validation of model-proposed actions.

The model proposes typed actions; it never sends commands. A response is accepted only
if it is exactly one JSON object (no Markdown fence, no trailing text), has no duplicate
keys or non-finite numbers, uses only allowlisted fields and action names, and every
identifier matches its strict form. Validation errors are generic on purpose so a
repair request reveals nothing about the hidden world.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Optional

from .scenario import OBJECT_ID_RE

MAX_RESPONSE_BYTES = 2048
MAX_REASON_CHARS = 160

TARGET_ACTIONS = ("move", "read", "take", "drop", "rescue", "activate")
ALL_ACTIONS = ("look",) + TARGET_ACTIONS + ("escape",)
ALLOWED_FIELDS = frozenset({"action", "target", "code", "reason"})
CODE_RE = re.compile(r"^[0-9]{3}$")

ACTION_SCHEMA_TEXT = (
    'Reply with exactly one JSON object and nothing else, for example '
    '{"action":"move","target":"library","reason":"short public reason"}. '
    'Fields: "action" (required) is one of look, move, read, take, drop, rescue, activate, escape. '
    '"target" is required for move (a room id) and for read, take, drop, rescue, activate '
    '(an object name exactly as shown, e.g. "notice.txt"); omit it for look and escape. '
    '"code" is required only for escape: a string of exactly three digits, e.g. "123". '
    '"reason" is optional, at most 160 characters. No other fields. No Markdown, no code fences.'
)


class ActionValidationError(ValueError):
    """Raised for malformed model output. The message is generic and safe to echo."""


@dataclass(frozen=True)
class Action:
    action: str
    target: Optional[str] = None
    code: Optional[str] = None
    reason: Optional[str] = None

    def to_public(self) -> dict:
        d = {"action": self.action}
        if self.target is not None:
            d["target"] = self.target
        if self.code is not None:
            d["code"] = self.code
        if self.reason:
            d["reason"] = self.reason
        return d

    def canonical_json(self) -> str:
        return json.dumps(self.to_public(), separators=(",", ":"), ensure_ascii=False)


def _no_duplicates(pairs):
    seen = {}
    for k, v in pairs:
        if k in seen:
            raise ActionValidationError("duplicate key in JSON object")
        seen[k] = v
    return seen


def _reject_constant(name):
    raise ActionValidationError("non-finite number in JSON")


def parse_strict_json_object(raw: str, max_bytes: int = MAX_RESPONSE_BYTES) -> dict:
    if not isinstance(raw, str):
        raise ActionValidationError("response is not text")
    if len(raw.encode("utf-8")) > max_bytes:
        raise ActionValidationError("response too long")
    text = raw.strip()
    if not text.startswith("{") or not text.endswith("}"):
        raise ActionValidationError("response must be exactly one JSON object with no other text")
    decoder = json.JSONDecoder(object_pairs_hook=_no_duplicates, parse_constant=_reject_constant)
    try:
        obj, end = decoder.raw_decode(text)
    except ActionValidationError:
        raise
    except (json.JSONDecodeError, RecursionError):
        raise ActionValidationError("response is not valid JSON")
    if end != len(text):
        raise ActionValidationError("response has trailing content after the JSON object")
    if not isinstance(obj, dict):
        raise ActionValidationError("response must be a JSON object")
    return obj


def _clean_reason(value) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ActionValidationError('"reason" must be a string')
    if len(value) > MAX_REASON_CHARS:
        raise ActionValidationError('"reason" is too long')
    if any(unicodedata.category(ch) in ("Cc", "Cf") for ch in value):
        raise ActionValidationError('"reason" contains control characters')
    value = value.strip()
    return value or None


def validate_action(obj: dict, room_ids: Iterable[str]) -> Action:
    room_ids = set(room_ids)
    extra = set(obj.keys()) - ALLOWED_FIELDS
    if extra:
        raise ActionValidationError("unknown field in action")
    name = obj.get("action")
    if not isinstance(name, str) or name not in ALL_ACTIONS:
        raise ActionValidationError('"action" must be one of the allowed action names')
    target = obj.get("target")
    code = obj.get("code")
    reason = _clean_reason(obj.get("reason"))

    if name == "look":
        if "target" in obj or "code" in obj:
            raise ActionValidationError("look takes no target or code")
        return Action("look", reason=reason)

    if name == "escape":
        if "target" in obj:
            raise ActionValidationError("escape takes no target")
        if not isinstance(code, str) or not CODE_RE.match(code):
            raise ActionValidationError('escape requires "code" as a string of exactly three digits')
        return Action("escape", code=code, reason=reason)

    # target actions
    if "code" in obj:
        raise ActionValidationError(f"{name} takes no code")
    if not isinstance(target, str):
        raise ActionValidationError(f'{name} requires a string "target"')
    if name == "move":
        if target not in room_ids:
            raise ActionValidationError("move target must be a room id")
    else:
        if not OBJECT_ID_RE.match(target):
            raise ActionValidationError("target must be an object name exactly as shown")
    return Action(name, target=target, reason=reason)


def parse_action(raw: str, room_ids: Iterable[str]) -> Action:
    return validate_action(parse_strict_json_object(raw), room_ids)
