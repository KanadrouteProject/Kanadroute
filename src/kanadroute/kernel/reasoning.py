"""Map client reasoning effort onto a model's supported thinking levels."""

from __future__ import annotations

from typing import Any

from kanadroute_sdk import CanonicalChatRequest, ModelDescriptor

_EFFORT_RANK = {
    "none": 0,
    "off": 0,
    "disabled": 0,
    "minimal": 1,
    "light": 1,
    "low": 2,
    "medium": 3,
    "high": 4,
    "xhigh": 5,
    "extra_high": 5,
    "max": 6,
}


def _norm(value: str | None) -> str:
    return str(value or "").strip().lower().replace("-", "_")


def map_reasoning_effort(requested: str | None, supported: list[str] | None) -> str | None:
    """Return a supported effort. `max`/`xhigh` collapse to the model's highest level."""
    levels = [_norm(x) for x in (supported or []) if str(x).strip()]
    req = _norm(requested)
    if not req:
        return requested
    if not levels:
        return requested
    if req in levels:
        # Preserve the model's original spelling when possible.
        for raw in supported or []:
            if _norm(raw) == req:
                return str(raw)
        return requested
    req_rank = _EFFORT_RANK.get(req)
    ranked = [(lvl, _EFFORT_RANK.get(lvl, -1)) for lvl in levels]
    if req_rank is None:
        return supported[-1] if supported else requested
    eligible = [lvl for lvl, rank in ranked if 0 <= rank <= req_rank]
    chosen = eligible[-1] if eligible else max(ranked, key=lambda item: item[1])[0]
    for raw in supported or []:
        if _norm(raw) == chosen:
            return str(raw)
    return chosen


def apply_model_caps(req: CanonicalChatRequest, descriptor: ModelDescriptor | None) -> CanonicalChatRequest:
    """Rewrite reasoning_effort so unsupported Max maps to the model maximum."""
    if descriptor is None:
        return req
    effort = req.reasoning_effort
    if not effort and isinstance(req.reasoning, dict):
        effort = req.reasoning.get("effort")
    mapped = map_reasoning_effort(str(effort) if effort else None, list(descriptor.reasoning_efforts or []))
    if not mapped or mapped == effort:
        return req
    update: dict[str, Any] = {"reasoning_effort": mapped}
    if isinstance(req.reasoning, dict):
        reasoning = dict(req.reasoning)
        reasoning["effort"] = mapped
        update["reasoning"] = reasoning
    return req.model_copy(update=update)
