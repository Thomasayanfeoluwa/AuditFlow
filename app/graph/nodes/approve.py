"""Approval pause node. Calls interrupt() with the review packet.

Spec §8A: "The approval node calls interrupt() and sends the review packet
(fields, flags, evidence, both readers' answers, agent notes) to the screen."

The node does NOT decide whether to approve — that happens in _after_approve
(build.py) AFTER the edited values have been re-validated by validate_after_approve.
This keeps the node side-effect-free, which is required because LangGraph
re-runs nodes from the top on resume.
"""

from __future__ import annotations

import uuid as _uuid
from typing import Any

from langgraph.types import interrupt

from app.db.models import Record
from app.db.session import SessionLocal
from app.graph.state import GraphState


def _coerce_edit_value(key: str, value: Any) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        if key in ("subtotal", "tax", "total"):
            return stripped.replace(",", "")
        return stripped
    return value


def _apply_edits(inv: Any, edits: dict[str, Any]) -> Any:
    if not edits:
        return inv
    if inv is None:
        from app.schemas import Invoice
        inv = Invoice()
    if hasattr(type(inv), "model_validate") and hasattr(inv, "model_dump"):
        data = inv.model_dump()
        fields = getattr(type(inv), "model_fields", {})
        for key, value in edits.items():
            if key in fields:
                data[key] = _coerce_edit_value(key, value)
        return type(inv).model_validate(data)
    for key, value in edits.items():
        if hasattr(inv, key):
            setattr(inv, key, _coerce_edit_value(key, value))
    return inv


def node_approve(state: GraphState) -> dict[str, Any]:
    flags = state.get("validation_flags") or []

    # Retrieve record_version from DB or state so the review screen knows the version
    record_version = 0
    record_id_str = state.get("record_id")
    if record_id_str:
        try:
            with SessionLocal() as db:
                rec = db.get(Record, _uuid.UUID(record_id_str))
                if rec is not None:
                    record_version = rec.version
        except Exception:
            pass

    packet = {
        "record_id": state.get("record_id"),
        "record_version": record_version,
        "reader1_values": (
            state["inv"].model_dump(mode="json") if state.get("inv") else None
        ),
        "reader2_values": (
            state["inv2"].model_dump(mode="json") if state.get("inv2") else None
        ),
        # All flags shown — the UI highlights the hard ones for the reviewer.
        "flags": [f.model_dump(mode="json") for f in flags],
        "investigation_summary": state.get("investigation_summary"),
        "investigator_actions": state.get("investigator_actions") or [],
        "route": state.get("route"),
        "decision_rounds": state.get("decision_rounds") or 0,
    }

    raw_decision = interrupt(packet)
    decision: dict[str, Any] | None
    if isinstance(raw_decision, dict):
        decision = {
            **raw_decision,
            "action": raw_decision.get("action"),
            "edits": raw_decision.get("edits") if isinstance(raw_decision.get("edits"), dict) else {},
            "reason": raw_decision.get("reason"),
            "role": raw_decision.get("role"),
        }
    else:
        decision = raw_decision

    result: dict[str, Any] = {"decision": decision}

    if isinstance(decision, dict):
        action = decision.get("action")
        edits = decision.get("edits") or {}

        # On modify: apply the reviewer's field edits to inv so validate_after_modify
        # re-checks the corrected values, not the originals.
        if action == "modify" and edits:
            inv = _apply_edits(state.get("inv"), edits)
            if inv is not None:
                result["inv"] = inv
            edited = sorted(set(state.get("edited_fields") or []) | set(edits.keys()))
            result["edited_fields"] = edited
            result["r14_flags"] = [
                f for f in (state.get("r14_flags") or [])
                if getattr(f, "field", None) not in edited
            ]
            result["decision_rounds"] = (state.get("decision_rounds") or 0) + 1

        # On approve: also apply edits if the reviewer corrected fields while approving.
        # validate_after_approve will re-run the checks on the corrected values.
        elif action == "approve" and edits:
            inv = _apply_edits(state.get("inv"), edits)
            if inv is not None:
                result["inv"] = inv
            edited = sorted(set(state.get("edited_fields") or []) | set(edits.keys()))
            result["edited_fields"] = edited
            result["r14_flags"] = [
                f for f in (state.get("r14_flags") or [])
                if getattr(f, "field", None) not in edited
            ]

    return result
