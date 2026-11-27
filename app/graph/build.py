"""LangGraph pipeline builder.

P7.1 wires extract → second_read → compare → validate → route → END.
Later gates extend the graph:
  P7.2 attaches PostgresSaver
  P7.3 exposes /ingest which invokes the graph in the background
  P7.4 wraps each node to write run_events rows
  P7.5 inserts investigate between route and END
  P7.6 inserts approve (with interrupt) and commit before END

Why build_graph takes a node_registry:
  Tests need to swap real node functions for mocks (no API cost, sub-second).
  The default registry uses the real functions. This keeps build_graph
  production-correct and test-friendly without duplicating the wiring.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Callable
from typing import Any

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph

from app.config import settings
from app.graph.nodes.compare import compare_readers
from app.graph.nodes.extract import extract_with_source
from app.graph.nodes.second_read import second_read
from app.graph.state import GraphState
from app.schemas import Flag, Invoice, ValidationContext
from app.validation.rules import validate

logger = logging.getLogger("app.graph.build")

NodeFn = Callable[[GraphState], dict[str, Any]]


def _compute_route(flags: list[Flag]) -> str:
    """Route decision from the flag list (README §8E)."""
    hard = [f for f in flags if f.severity == "hard"]
    soft = [f for f in flags if f.severity == "soft"]
    if any(f.rule_id == "R7" for f in hard):
        return "blocked"
    if hard:
        return "needs_review"
    if soft:
        return "needs_review_note"
    return "auto_approve"


def node_extract(state: GraphState) -> dict[str, Any]:
    inv, source = extract_with_source(
        state["text"], state.get("img_bytes"), state["mime"]
    )
    return {"inv": inv, "inv_source": source}


def node_second_read(state: GraphState) -> dict[str, Any]:
    inv2, quotes2, r2_model = second_read(state["ocr_text"])
    return {"inv2": inv2, "quotes2": quotes2, "r2_model": r2_model}


def node_compare(state: GraphState) -> dict[str, Any]:
    r1 = state.get("inv") or Invoice()
    r2 = state.get("inv2")
    flags = compare_readers(r1, r2, state.get("quotes2", {}), state["ocr_text"])
    return {"r14_flags": flags}


def node_validate(state: GraphState) -> dict[str, Any]:
    # Phase 7.1: cross-document context (existing_records, vendor_history) is
    # empty for single-document pipeline tests. A later gate loads them from
    # the database before invoking the graph.
    ctx = ValidationContext(
        reader1=state.get("inv") or Invoice(),
        reader2=state.get("inv2") or Invoice(),
        reader2_quotes=state.get("quotes2", {}),
        document_text=state["ocr_text"],
        existing_records=[],
        vendor_history=[],
    )
    result = validate(ctx)
    for f in state.get("r14_flags", []):
        result.add(f)
    return {"validation_flags": list(result.flags)}


def node_route(state: GraphState) -> dict[str, Any]:
    return {"route": _compute_route(state.get("validation_flags", []))}


def _default_nodes() -> dict[str, NodeFn]:
    return {
        "extract": node_extract,
        "second_read": node_second_read,
        "compare": node_compare,
        "validate": node_validate,
        "route": node_route,
    }


# P7.2 — Durable checkpointer (Uses the PostgreSQL checkpointer)

_checkpointer_cache: dict[str, PostgresSaver] = {}


def _resolve_db_url() -> str:
    """Same logic as migrations/env.py: env var first, settings second."""
    return os.environ.get("DATABASE_URL") or settings.database_url


def _to_psycopg_dsn(url: str) -> str:
    """psycopg3 does not accept the '+psycopg' driver suffix. Strip it."""
    return re.sub(r"^postgresql\+psycopg2?://", "postgresql://", url)


def get_checkpointer() -> PostgresSaver:
    """One connection per process. Creates checkpoint tables on first call."""
    db_url = _resolve_db_url()
    if db_url in _checkpointer_cache:
        return _checkpointer_cache[db_url]
    conn = psycopg.connect(_to_psycopg_dsn(db_url), autocommit=True)
    cp = PostgresSaver(conn)
    cp.setup()
    _checkpointer_cache[db_url] = cp
    return cp


def build_graph_persistent(node_registry: dict[str, NodeFn] | None = None):
    checkpointer = get_checkpointer()
    return build_graph(checkpointer=checkpointer, node_registry=node_registry)


def build_graph(checkpointer=None, node_registry: dict[str, NodeFn] | None = None):
    """Compile the Phase 7.1 graph.

    checkpointer: pass a LangGraph checkpointer for pause/resume (P7.2).
                  None = no persistence, one-shot execution (P7.1).
    node_registry: override node functions (tests use this). Default = real nodes.
    """
    nodes = node_registry or _default_nodes()

    builder = StateGraph(GraphState)
    for name, fn in nodes.items():
        builder.add_node(name, fn)

    builder.add_edge(START, "extract")
    builder.add_edge("extract", "second_read")
    builder.add_edge("second_read", "compare")
    builder.add_edge("compare", "validate")
    builder.add_edge("validate", "route")
    builder.add_edge("route", END)

    return builder.compile(checkpointer=checkpointer)
