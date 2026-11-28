"""Approval pause node. Calls interrupt() with the review packet.

Spec §8A: "The approval node calls interrupt() and sends the review packet
(fields, flags, evidence, both readers' answers, agent notes) to the screen."

The node does NOT decide whether to approve — that happens in _after_approve
(build.py) AFTER the edited values have been re-validated by validate_after_approve.
This keeps the node side-effect-free, which is required because LangGraph
re-runs nodes from the top on resume.
"""

from __future__ import annotations

from typing import Any

from langgraph.types import interrupt

from app.graph.state import GraphState


def node_approve(state: GraphState) -> dict[str, Any]:
    flags = state.get("validation_flags") or []

    packet = {
        "record_id": state.get("record_id"),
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
    decision = interrupt(packet)

    result: dict[str, Any] = {"decision": decision}

    # On modify: apply the reviewer's field edits to inv so validate_after_modify
    # re-checks the corrected values, not the originals.
    if (
        isinstance(decision, dict)
        and decision.get("action") == "modify"
        and isinstance(decision.get("edits"), dict)
    ):
        inv = state.get("inv")
        if inv is not None:
            for key, value in decision["edits"].items():
                if hasattr(inv, key):
                    setattr(inv, key, value)
            result["inv"] = inv
        result["decision_rounds"] = (state.get("decision_rounds") or 0) + 1

    # On approve: also apply edits if the reviewer corrected fields while approving.
    # validate_after_approve will re-run the checks on the corrected values.
    if (
        isinstance(decision, dict)
        and decision.get("action") == "approve"
        and isinstance(decision.get("edits"), dict)
    ):
        inv = state.get("inv")
        if inv is not None:
            for key, value in decision["edits"].items():
                if hasattr(inv, key):
                    setattr(inv, key, value)
            result["inv"] = inv

    return result
