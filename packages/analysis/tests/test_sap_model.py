"""SAP Commerce model v2 (P13 S2) on the synthetic ``sap-commerce-flows`` fixture.

Covered:
- business processes, jobs and schedules, integrations, Solr, OCC endpoints and DTO fields,
  events, and configuration keys;
- their graph relations with line evidence, and capability states;
- configuration values that are never stored;
- the change model between a merge base and a head.

Nothing is executed; inputs are never modified.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from crp_analysis.frameworks import registry
from crp_analysis.frameworks.base import PackReport
from crp_analysis.frameworks.sap_model import (
    SapModel,
    _cells,
    build_model,
    change_summary,
    diff_models,
)
from crp_analysis.graph.extract import extract_facts
from crp_analysis.graph.resolve import EdgeSpec, GraphData, build_graph
from crp_analysis.policy import classify
from crp_analysis.structure import grammar_for
from crp_devtools.testing.fixture_projects import prepare_fixture

CUSTOM = "core-customize/hybris/bin/custom/"
ITEMS = CUSTOM + "shopcore/resources/shopcore-items.xml"
SPRING = CUSTOM + "shopcore/resources/shopcore-spring.xml"
PROCESS = CUSTOM + "shopcore/resources/shopcore/processes/order-process.xml"
IMPEX = CUSTOM + "shopcore/resources/impex/essentialdata-shop.impex"
BEANS = CUSTOM + "shopocc/resources/shopocc-beans.xml"
CONTROLLER = CUSTOM + "shopocc/src/com/shop/occ/controllers/LoyaltyController.java"
LOCAL = "core-customize/hybris/config/local.properties"
PROJECT = CUSTOM + "shopcore/project.properties"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return prepare_fixture("sap-commerce-flows", tmp_path / "src")


def _texts(root: Path) -> dict[str, str]:
    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    detection = registry.detect(set(files))
    return {f: (root / f).read_text() for f in files if registry.wants(f, detection)}


def _graph(root: Path) -> tuple[GraphData, PackReport]:
    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    languages = {f: classify(f).language for f in files}
    sources = {f: lang for f, lang in languages.items() if grammar_for(f, lang)}
    facts = {f: extract_facts((root / f).read_bytes(), f, lang) for f, lang in sources.items()}
    texts = _texts(root)
    prepared = registry.prepare(texts, registry.detect(set(files)))
    data = build_graph(
        sources=sources,
        facts=facts,
        known_files=dict.fromkeys(files, "ANALYZABLE"),
        modules=prepared.modules,
        tsconfigs=[],
    )
    [report] = registry.map_packs(data, texts, prepared)
    return data, report


def _edge(data: GraphData, relation: str, target_ref: str, path_end: str) -> EdgeSpec:
    found = [
        e
        for e in data.edges
        if e.relation == relation
        and e.target_ref == target_ref
        and (e.path or "").endswith(path_end)
    ]
    assert len(found) == 1, (relation, target_ref, path_end, found)
    return found[0]


def test_the_model_reads_every_area_with_line_evidence(root: Path) -> None:
    model = build_model(_texts(root))
    expected = {
        "item_attribute:Order.erpOrderId": "type=java.lang.String;persistence=property;"
        "modifiers=unique=true",
        "bean_alias:checkoutService": "defaultShopCheckoutService",
        "process:order-process": "start=checkFraud;"
        "class=de.hybris.platform.orderprocessing.model.OrderProcessModel",
        "process_step:order-process:waitForErp": "wait;event=ErpOrderConfirmed",
        "process_transition:order-process:checkFraud:OK": "sendOrderToErp",
        "cron_job:erpOrderResendCronJob": "type=CronJob;job=erpOrderResendJob",
        "trigger:erpOrderResendCronJob": "0 0/15 * * * ?",
        "integration_item:ShopErpOrder:Order": "Order",
        "integration_attribute:ShopErpOrder:Order:erpOrderId": "Order:erpOrderId",
        "outbound_stream:erpOrderStream": "channel=erpOrderChannel;type=Order",
        "solr_property:shopProductType:loyaltyPoints": "type=int;"
        "provider=loyaltyPointsValueProvider;parameter=",
        "occ_endpoint:GET /{baseSiteId}/loyalty/{customerId}": "LoyaltyController.account->"
        "LoyaltyWsDTO",
        "dto_property:com.shop.occ.dto.LoyaltyWsDTO.tier": "String",
        "event:com.shop.core.event.OrderPlacedEvent": "AbstractEvent",
        "listener:com.shop.core.event.OrderPlacedEventListener": "OrderPlacedEvent",
    }
    for fid, signature in expected.items():
        assert model.facts[fid].signature == signature, fid
    lines = {path: text.splitlines() for path, text in _texts(root).items()}
    for fact in model.facts.values():
        assert fact.line is not None and 1 <= fact.line <= len(lines[fact.path]), fact
    # The endpoint's annotation spans two lines; its evidence is the line it starts on.
    endpoint = model.facts["occ_endpoint:GET /{baseSiteId}/loyalty/{customerId}"]
    assert lines[endpoint.path][endpoint.line - 1].strip().startswith("@RequestMapping")


def test_configuration_values_are_never_stored(root: Path) -> None:
    stored = json.dumps(build_model(_texts(root)).to_json())
    assert "not-a-real-password" not in stored and "erp.example.test" not in stored
    model = build_model(_texts(root))
    assert model.facts[f"config_key:shop.erp.password@{LOCAL}"].signature == ""  # presence only
    assert len(model.facts[f"config_key:shop.loyalty.rate@{PROJECT}"].signature) == 16
    data, _ = _graph(root)
    assert all(e.text is None for e in data.edges if (e.path or "").endswith(".properties"))
    assert "not-a-real-password" not in json.dumps([e.text for e in data.edges])
    url = build_model({LOCAL: "shop.sync.url=https://user:pass@erp.example.test/x\n"})
    assert url.facts[f"config_key:shop.sync.url@{LOCAL}"].signature == ""


def test_relations_join_the_graph_with_evidence(root: Path) -> None:
    data, report = _graph(root)
    expected = [
        ("has_step", "order-process:checkFraud", "resolved", "order-process.xml"),
        ("runs_bean", "checkFraudAction", "resolved", "order-process.xml"),
        ("transition", "order-process:sendOrderToErp", "resolved", "order-process.xml"),
        ("defines_process", "order-process.xml", "resolved", "shopcore-spring.xml"),
        ("starts_process", "order-process", "resolved", "shopcore-spring.xml"),
        ("starts_process", "order-process", "resolved", "DefaultShopCheckoutService.java"),
        ("publishes", "OrderPlacedEvent", "resolved", "DefaultShopCheckoutService.java"),
        ("listens_to", "OrderPlacedEvent", "resolved", "OrderPlacedEventListener.java"),
        ("reads_property", "shop.loyalty.rate", "resolved", "DefaultShopCheckoutService.java"),
        ("handled_by", "com.shop.occ.controllers.LoyaltyController", "resolved", "Controller.java"),
        ("returns", "LoyaltyWsDTO", "resolved", "LoyaltyController.java"),
        ("runs_bean", "erpOrderResendJob", "resolved", ".impex"),
        ("runs_job", "erpOrderResendJob", "resolved", ".impex"),
        ("schedules", "erpOrderResendCronJob", "resolved", ".impex"),
        ("exposes_type", "Order", "resolved", ".impex"),  # Order is extended in items.xml
        ("exposes_attribute", "Order.erpOrderId", "resolved", ".impex"),
        ("exposes_attribute", "Order.code", "declared", ".impex"),
        ("sends", "ShopErpOrder", "resolved", ".impex"),
        ("streams_type", "Order", "resolved", ".impex"),
        ("value_provider", "loyaltyPointsValueProvider", "resolved", ".impex"),
        ("indexes_type", "Product", "declared", ".impex"),
    ]
    lines = {path: text.splitlines() for path, text in _texts(root).items()}
    for relation, ref, classification, path_end in expected:
        edge = _edge(data, relation, ref, path_end)
        assert edge.classification == classification, (relation, ref, edge.reason)
        assert edge.text == " ".join(lines[edge.path][edge.start_line - 1].split())[:300]
    types = {n.attributes["component_type"] for n in data.nodes.values() if n.kind == "component"}
    assert types >= {"process", "process_step", "job", "cron_job", "event", "occ_endpoint", "dto"}
    states = {c.id: c.state for c in report.capabilities}
    assert states["processes"] == states["jobs"] == states["integrations"] == "available"
    assert states["events"] == states["search"] == states["configuration"] == "available"
    assert states["apis"] == "partial" and states["cms_storefront"] == "unavailable"
    assert report.adapter == "crp-pack-sap-commerce-v2"
    stored = SapModel.from_json(data.diagnostics["sap_model"])  # type: ignore[arg-type]
    assert stored.facts == build_model(_texts(root)).facts


def test_an_upload_without_processes_says_so(root: Path) -> None:
    (root / PROCESS).unlink()
    _, report = _graph(root)
    processes = next(c for c in report.capabilities if c.id == "processes")
    assert processes.state == "unavailable" and processes.detail.startswith("none found")


def _edit(root: Path, path: str, old: str, new: str) -> None:
    target = root / path
    text = target.read_text()
    assert old in text, (path, old)
    target.write_text(text.replace(old, new))


def test_the_change_model_names_what_a_pull_request_changes(root: Path, tmp_path: Path) -> None:
    base = build_model(_texts(root))
    head_root = tmp_path / "head"
    shutil.copytree(root, head_root)
    _edit(
        head_root,
        ITEMS,
        '        <attribute qualifier="deliveryInstructions" type="java.lang.String">\n'
        '          <persistence type="property"/>\n        </attribute>\n',
        "",
    )
    _edit(
        head_root,
        ITEMS,
        '<attribute qualifier="points" type="java.lang.Integer">',
        '<attribute qualifier="points" type="java.lang.Long">',
    )
    _edit(
        head_root, SPRING, 'name="defaultShopCheckoutService" alias', 'name="customCheckout" alias'
    )
    _edit(
        head_root,
        PROCESS,
        '<transition name="OK" to="sendOrderToErp"/>',
        '<transition name="OK" to="waitForErp"/>',
    )
    _edit(
        head_root,
        IMPEX,
        ";erpOrderResendCronJob;0 0/15 * * * ?",
        ";erpOrderResendCronJob;0 0 * * * ?",
    )
    _edit(head_root, BEANS, '    <property name="tier" type="String"/>\n', "")
    _edit(head_root, PROJECT, "shop.fraud.threshold=500", "shop.fraud.threshold=900")
    _edit(head_root, LOCAL, "not-a-real-password", "another-fake-value")
    _edit(
        head_root,
        CONTROLLER,
        '@RequestMapping(value = "/{customerId}",',
        '@RequestMapping(value = "/{customerId}/account",',
    )
    head = build_model(_texts(head_root))

    labels = {c.label for c in diff_models(base, head)}
    assert labels == {
        "Item attribute Order.deliveryInstructions removed",
        "Data or DTO field com.shop.occ.dto.LoyaltyWsDTO.tier removed",
        "OCC endpoint GET /{baseSiteId}/loyalty/{customerId} removed",
        "Item attribute LoyaltyAccount.points changed (type=java.lang.Integer;persistence="
        "property;modifiers= → type=java.lang.Long;persistence=property;modifiers=)",
        "Bean alias checkoutService now points to customCheckout",
        "Process transition order-process:checkFraud:OK now goes to waitForErp",
        "Cron schedule erpOrderResendCronJob changed (0 0/15 * * * ? → 0 0 * * * ?)",
        "Configuration property shop.fraud.threshold: value changed",
        "OCC endpoint GET /{baseSiteId}/loyalty/{customerId}/account added",
    }  # the password's new value is not compared: presence only
    changes = diff_models(base, head)
    assert [c.change for c in changes][:3] == ["removed", "removed", "removed"]  # removals first
    summary = change_summary(base, head)
    assert summary is not None and summary["count"] == 9 and not summary["truncated"]
    assert summary["by_area"]["Type system"] == {"added": 0, "changed": 1, "removed": 1}
    removed = next(i for i in summary["items"] if i["key"] == "Order.deliveryInstructions")
    assert removed["path"] == ITEMS and removed["line"] is not None
    assert change_summary(None, head) is None
    assert diff_models(base, base) == []


def test_impex_cells_and_removals() -> None:
    assert _cells(';a;"b;c";"say ""hi""";') == ["", "a", "b;c", 'say "hi"', ""]
    model = build_model(
        {
            "x/core.impex": "REMOVE IntegrationObject;code[unique=true]\n;OldIntegration\n"
            "INSERT_UPDATE IntegrationObject;code[unique=true]\n;NewIntegration\n"
        }
    )
    assert set(model.facts) == {"integration_object:NewIntegration"}


def test_storefront_controllers_and_non_configuration_reads() -> None:
    model = build_model(
        {
            "shopstorefront/src/com/shop/web/CartPageController.java": (
                'package com.shop.web;\n@Controller\n@RequestMapping("/cart")\n'
                "public class CartPageController {\n"
                '    @GetMapping("/summary")\n'
                "    public String summary(final Model model) {\n"
                '        String name = json.getString("name");\n'
                '        return Config.getParameter("shop.cart.limit");\n    }\n}\n'
            )
        }
    )
    assert (
        model.facts["web_endpoint:GET /cart/summary"].signature
        == "CartPageController.summary->String"
    )
    reads = [link.target for link in model.links if link.relation == "reads_property"]
    assert reads == [("config_name", "shop.cart.limit")]  # "name" has no dot: not configuration


def test_the_summary_comment_lists_sap_changes_escaped() -> None:
    from crp_analysis.sources.publication import summary_markdown

    text = summary_markdown(
        {"review_id": "r", "head_sha": "a" * 40, "pr_number": 3},
        {
            "state": "SUCCEEDED",
            "new": 0,
            "sap_changes": {
                "count": 12,
                "by_area": {"Type system": {"added": 0, "changed": 1, "removed": 1}},
                "top": ["Item attribute Order.deliveryInstructions removed", "Bean *x* [y]"],
            },
        },
        None,
    )
    assert "SAP Commerce changes (12): Type system: 1 removed, 1 changed." in text
    assert "- Item attribute Order.deliveryInstructions removed" in text
    assert "- Bean \\*x\\* \\[y\\]" in text  # repository text stays inert Markdown
    assert "- … and 10 more in refactorX" in text
    assert "SAP Commerce" not in summary_markdown(
        {"review_id": "r", "head_sha": "a" * 40}, {"state": "SUCCEEDED"}, None
    )
