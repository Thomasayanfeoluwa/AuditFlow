"""P7.2 — prove the checkpointer saves and reloads state."""

import os
import uuid

import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.config import settings
from app.graph.build import build_graph, build_graph_persistent


def _mocks():
    def extract(s): return {"inv": None, "inv_source": "mock"}
    def second(s): return {"inv2": None, "quotes2": {}, "r2_model": "mock"}
    def compare(s): return {"r14_flags": []}
    def validate(s): return {"validation_flags": []}
    def route(s): return {"route": "auto_approve"}
    return {
        "extract": extract, "second_read": second, "compare": compare,
        "validate": validate, "route": route,
    }


def _input(tid: str) -> dict:
    return {"record_id": tid, "text": "", "img_bytes": None, "mime": "", "ocr_text": ""}


def test_memory_checkpointer_saves_state():
    graph = build_graph(checkpointer=MemorySaver(), node_registry=_mocks())
    tid = "mem-" + uuid.uuid4().hex[:8]
    cfg = {"configurable": {"thread_id": tid}}

    result = graph.invoke(_input(tid), config=cfg)
    assert result["route"] == "auto_approve"

    reloaded = graph.get_state(cfg)
    assert reloaded.values["route"] == "auto_approve"


def test_postgres_checkpointer_saves_state():
    db_url = os.environ.get("DATABASE_URL") or settings.database_url
    try:
        graph = build_graph_persistent(node_registry=_mocks())
    except Exception as e:
        pytest.skip(f"Postgres not reachable ({db_url}): {e}")
        return

    tid = "pg-" + uuid.uuid4().hex
    cfg = {"configurable": {"thread_id": tid}}

    result = graph.invoke(_input(tid), config=cfg)
    assert result["route"] == "auto_approve"

    # Fresh graph — proves state came from Postgres, not RAM
    graph2 = build_graph_persistent(node_registry=_mocks())
    reloaded = graph2.get_state(cfg)
    assert reloaded.values["route"] == "auto_approve"
