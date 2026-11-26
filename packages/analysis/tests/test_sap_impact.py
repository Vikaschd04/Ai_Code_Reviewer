"""Business impact of SAP Commerce changes (P13 S3a): from the change model and changed code, through
the head's dependency graph, to business flows with risk, confidence and an evidence chain."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from crp_analysis.frameworks.sap_model import SapChange, build_model, diff_models
from crp_analysis.impact.sap_impact import (
    MAX_DEPTH,
    Edge,
    ImpactGraph,
    Node,
    assess,
    brief,
)
from crp_devtools.testing.fixture_projects import prepare_fixture

from .test_sap_model import BEANS, IMPEX, ITEMS, PROCESS, PROJECT, _graph, _texts

ACTION = (
    "core-customize/hybris/bin/custom/shopcore/src/com/shop/core/actions/SendOrderToErpAction.java"
)
REMOVED = (
    '        <attribute qualifier="deliveryInstructions" type="java.lang.String">\n'
    '          <persistence type="property"/>\n        </attribute>\n'
)


@pytest.fixture
def base(tmp_path: Path) -> Path:
    return prepare_fixture("sap-commerce-flows", tmp_path / "base")


def _head(base: Path, tmp: Path, edits: list[tuple[str, str, str]]) -> Path:
    head = tmp / "head"
    shutil.copytree(base, head)
    for path, old, new in edits:
        text = (head / path).read_text()
        assert old in text, (path, old)
        (head / path).write_text(text.replace(old, new))
    return head


def _assess(base: Path, head: Path, paths: list[str] | None = None, findings=()):  # type: ignore[no-untyped-def]
    changes = diff_models(build_model(_texts(base)), build_model(_texts(head)))
    data, _ = _graph(head)
    return assess(changes, paths or [], ImpactGraph.from_graph_data(data), findings)


def test_sap_changes_reach_the_flows_they_can_break(base: Path, tmp_path: Path) -> None:
    head = _head(
        base,
        tmp_path,
        [
            (ITEMS, REMOVED, ""),
            (
                PROCESS,
                '<transition name="OK" to="sendOrderToErp"/>',
                '<transition name="OK" to="waitForErp"/>',
            ),
            (BEANS, '    <property name="tier" type="String"/>\n', ""),
            (IMPEX, ";erpOrderResendCronJob;0 0/15 * * * ?", ";erpOrderResendCronJob;0 0 * * * ?"),
        ],
    )
    report = _assess(base, head)
    flows = {(f["kind"], f["name"]): f for f in report["flows"]}
    assert {k: (f["risk"], f["confidence"]) for k, f in flows.items()} == {
        ("Business process", "order-process"): ("high", "direct"),
        ("Integration", "ShopErpOrder"): ("high", "direct"),
        ("API", "LoyaltyController endpoints"): ("high", "direct"),
        ("Scheduled job", "erpOrderResendJob"): ("low", "direct"),
    }
    erp = flows[("Integration", "ShopErpOrder")]
    assert [s["label"] for s in erp["chain"]] == [
        "Item attribute Order.deliveryInstructions removed",
        "Item type Order",
        "Outbound sync stream erpOrderStream",
    ]
    assert [s["relation"] for s in erp["chain"]] == ["", "part of", "streams_type"]
    lines = {p: t.splitlines() for p, t in _texts(head).items()}
    for flow in report["flows"]:
        for step in flow["chain"][1:]:  # every hop cites a line of the head
            assert step["path"] in lines and 1 <= step["line"] <= len(lines[step["path"]])
    api = flows[("API", "LoyaltyController endpoints")]
    assert api["anchors"][0]["label"] == "OCC endpoint GET /{baseSiteId}/loyalty/{customerId}"
    assert report["counts"] == {"high": 3, "medium": 0, "low": 1}
    assert report["unreached"] == []
    assert any("generated model classes" in n for n in report["not_visible"])
    assert brief(report) == {
        "counts": {"high": 3, "medium": 0, "low": 1},
        "top": [
            {"name": f["name"], "kind": f["kind"], "risk": f["risk"], "confidence": f["confidence"]}
            for f in report["flows"][:5]
        ],
        "unreached": 0,
    }
    assert brief(None) is None


def test_code_in_a_process_action_reaches_the_process(base: Path, tmp_path: Path) -> None:
    head = _head(
        base,
        tmp_path,
        [
            (
                ACTION,
                "public class SendOrderToErpAction {",
                "public class SendOrderToErpAction {\n    int retries = 3;",
            )
        ],
    )
    report = _assess(base, head, [ACTION], [(ACTION, "high"), (ACTION, "low")])
    [flow] = report["flows"]
    assert (flow["name"], flow["risk"], flow["confidence"]) == ("order-process", "medium", "direct")
    assert [s["relation"] for s in flow["chain"]] == ["", "implemented_by", "runs_bean", "has_step"]
    assert flow["new_problems_on_path"] == 1  # the new high finding is on the path; low is not


def test_a_change_that_reaches_no_flow_is_named_never_called_safe(
    base: Path, tmp_path: Path
) -> None:
    head = _head(base, tmp_path, [(PROJECT, "shop.loyalty.rate=2", "shop.loyalty.rate=3")])
    report = _assess(base, head)
    assert report["flows"] == []
    assert report["unreached"] == ["Configuration property shop.loyalty.rate: value changed"]
    assert any("runtime" in n for n in report["not_visible"])


def test_a_removed_endpoint_is_itself_an_impact() -> None:
    change = SapChange(
        "occ_endpoint",
        "GET /{baseSiteId}/loyalty/{id}",
        "removed",
        "LoyaltyController.account->LoyaltyWsDTO",
        None,
        "x/LoyaltyController.java",
        12,
    )
    [flow] = assess([change], [], ImpactGraph())["flows"]
    assert (flow["name"], flow["risk"], flow["confidence"]) == (
        "LoyaltyController endpoints",
        "high",
        "direct",
    )


def _hand_graph(hops: int, relation: str) -> ImpactGraph:
    graph = ImpactGraph()
    graph.add_node(
        Node("component:sap:config_key:k", "component", "config_key", "k", "a.properties", 1)
    )
    previous = "component:sap:config_key:k"
    for index in range(hops):
        key = f"type:T{index}"
        graph.add_node(Node(key, "type", None, f"T{index}", f"T{index}.java", 1))
        graph.add_edge(Edge(key, previous, relation, f"T{index}.java", 2))
        previous = key
    graph.add_node(Node("component:sap:process:p", "component", "process", "p", "p.xml", 1))
    graph.add_edge(Edge("component:sap:process:p", previous, "has_step", "p.xml", 3))
    return graph


def test_code_references_lower_confidence_and_distance_lowers_risk() -> None:
    change = SapChange("config_key", "k@a.properties", "removed", "", None, "a.properties", 1)
    near = assess([change], [], _hand_graph(1, "imports"))["flows"][0]
    assert (near["confidence"], near["score"]) == ("inferred", 3.0)
    far = assess([change], [], _hand_graph(4, "reads_property"))["flows"][0]
    assert (far["confidence"], far["score"]) == ("direct", 2.4)  # five hops: 3 x 0.8
    farther = assess([change], [], _hand_graph(5, "reads_property"))["flows"][0]
    assert farther["score"] == 1.8  # six hops: 3 x 0.6
    assert assess([change], [], _hand_graph(MAX_DEPTH, "reads_property"))["flows"] == []


def test_the_summary_comment_names_the_flows_and_never_says_safe() -> None:
    from crp_analysis.sources.publication import summary_markdown

    info = {"review_id": "r", "head_sha": "a" * 40, "pr_number": 3}
    text = summary_markdown(
        info,
        {
            "state": "SUCCEEDED",
            "impact": {
                "counts": {"high": 1, "medium": 0, "low": 1},
                "top": [
                    {
                        "name": "order-process",
                        "kind": "Business process",
                        "risk": "high",
                        "confidence": "direct",
                    },
                    {"name": "Cart_[x]", "kind": "API", "risk": "low", "confidence": "inferred"},
                ],
                "unreached": 2,
            },
        },
        None,
    )
    assert "Business impact (provisional weights): 1 high, 1 low." in text
    assert "- High: Business process order-process (through SAP configuration)" in text
    assert "- Low: API Cart\\_\\[x\\] (through code references)" in text
    assert "- 2 change(s) reached no business flow in the model" in text
    none = summary_markdown(
        info, {"state": "SUCCEEDED", "impact": {"counts": {}, "top": [], "unreached": 3}}, None
    )
    assert "That is not proof that nothing breaks." in none and "safe" not in none.lower()
