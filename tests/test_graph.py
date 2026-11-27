"""P7.1 — prove the graph traverses all five nodes in the exact order.

Mock nodes, no API calls, no cost. This test cannot fail because of a
rate limit; it can only fail because of a wiring bug in build_graph().
"""

from app.graph.build import build_graph


def test_graph_traverses_nodes_in_order():
    visited: list[str] = []

    def mock_extract(state):
        visited.append("extract")
        return {"inv": None, "inv_source": "mock"}

    def mock_second_read(state):
        visited.append("second_read")
        return {"inv2": None, "quotes2": {}, "r2_model": "mock"}

    def mock_compare(state):
        visited.append("compare")
        return {"r14_flags": []}

    def mock_validate(state):
        visited.append("validate")
        return {"validation_flags": []}

    def mock_route(state):
        visited.append("route")
        return {"route": "auto_approve"}

    graph = build_graph(node_registry={
        "extract": mock_extract,
        "second_read": mock_second_read,
        "compare": mock_compare,
        "validate": mock_validate,
        "route": mock_route,
    })

    final = graph.invoke(
        {"record_id": "test", "text": "", "img_bytes": None, "mime": "", "ocr_text": ""},
        config={"configurable": {"thread_id": "test"}},
    )

    assert visited == ["extract", "second_read", "compare", "validate", "route"]
    assert final["route"] == "auto_approve"


def test_build_graph_compiles_with_real_nodes():
    """Real build_graph must import and compile. If any real node has a wrong
    signature or a typo, this test fails at compile time — before any API call."""
    graph = build_graph()
    assert graph is not None
