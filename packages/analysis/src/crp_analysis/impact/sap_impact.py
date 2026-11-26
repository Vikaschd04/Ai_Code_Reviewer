"""Business impact of a change on an SAP Commerce project (P13 S3a; plan §5.2 D; ADR 0030).

Deterministic, no AI. Starting points are:
- the SAP change model (``sap_model.diff_models``);
- the classes in changed source files.

From each starting point the engine walks the head's dependency graph *backwards* ("who depends on
this?"), bounded in depth. It stops at **business anchors**:
- business processes;
- OCC and storefront endpoints;
- integration objects, outbound channels and sync streams;
- scheduled jobs;
- Solr indexed types.

Anchors are grouped into suggested **business flows**:
- a process;
- an integration object with its channels and streams;
- a controller's endpoints;
- a job with its cron jobs;
- an indexed type.

Each flow gets:
- **risk**: high, medium or low. The weight of the strongest change reaching it is lowered with
  distance and raised by new high/critical problems on the way. The weights are provisional
  until the SAP expert's review (owner decision 8).
- **confidence**:
  - *direct*: reached through SAP configuration relations only;
  - *inferred*: the path uses code references (imports, inheritance), which can over-reach.
- **an evidence chain** with file and line for every hop.

The engine never says "safe". It lists the changes that reach no flow, and what the source model
cannot see.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from crp_analysis.frameworks.sap_model import KIND_LABELS, SapChange

IMPACT_VERSION = "crp-impact-v1"
MAX_DEPTH = 8
MAX_VISITS = 20_000
MAX_FLOWS = 50
CODE_RELATIONS = frozenset({"imports", "references", "extends", "implements", "depends_on"})
SKIP_RELATIONS = frozenset({"depends_on", "loads_extension", "imports_data"})  # too broad
ANCHORS = {
    "process": "Business process",
    "occ_endpoint": "API",
    "web_endpoint": "Storefront",
    "integration_object": "Integration",
    "outbound_channel": "Integration",
    "outbound_stream": "Integration",
    "cron_job": "Scheduled job",
    "job": "Scheduled job",
    "solr_indexed_type": "Search",
}
_FLOW_FORWARD = {"sends", "streams_through", "runs_job", "handled_by"}
# Provisional weights (5 = can break a flow outright); reviewed by the SAP expert before use in a
# merge gate. Added artefacts weigh 1 unless listed.
_WEIGHTS: dict[tuple[str, str], float] = {
    **{
        (k, c): 5
        for k in ("process", "process_step", "process_transition")
        for c in ("removed", "changed")
    },
    **{(k, "added"): 3 for k in ("process_step", "process_transition")},
    ("item_attribute", "removed"): 5,
    ("item_attribute", "changed"): 4,
    ("item_type", "removed"): 5,
    ("item_type", "changed"): 4,
    ("relation", "removed"): 4,
    ("relation", "changed"): 4,
    ("enum_value", "removed"): 3,
    ("bean_alias", "changed"): 4,
    ("bean_alias", "removed"): 4,
    ("bean", "removed"): 4,
    ("bean", "changed"): 3,
    ("occ_endpoint", "removed"): 5,
    ("occ_endpoint", "changed"): 4,
    ("web_endpoint", "removed"): 4,
    ("web_endpoint", "changed"): 3,
    ("dto_property", "removed"): 5,  # a field gone from an API response breaks clients
    ("dto_property", "changed"): 4,
    **{
        (k, c): 5
        for k in ("integration_object", "integration_item", "integration_attribute")
        for c in ("removed", "changed")
    },
    **{(k, c): 4 for k in ("outbound_channel", "outbound_stream") for c in ("removed", "changed")},
    **{
        (k, c): 2
        for k in (
            "solr_indexed_type",
            "solr_property",
            "job",
            "cron_job",
            "trigger",
            "event",
            "listener",
        )
        for c in ("removed", "changed")
    },
    ("config_key", "changed"): 2,
    ("config_key", "removed"): 3,
}
CODE_CHANGE_WEIGHT = 3.0
_SEVERE = frozenset({"critical", "high"})


@dataclass(frozen=True, slots=True)
class Node:
    key: str
    kind: str  # file, type, component, external, module, ...
    component_type: str | None
    label: str
    path: str | None
    line: int | None


@dataclass(frozen=True, slots=True)
class Edge:
    source: str
    target: str
    relation: str
    path: str | None
    line: int | None


@dataclass(slots=True)
class ImpactGraph:
    nodes: dict[str, Node] = field(default_factory=dict)
    incoming: dict[str, list[Edge]] = field(default_factory=dict)
    outgoing: dict[str, list[Edge]] = field(default_factory=dict)
    by_path: dict[str, list[str]] = field(default_factory=dict)  # file and type nodes per path

    def add_node(self, node: Node) -> None:
        self.nodes[node.key] = node
        if node.path and node.kind in {"file", "type"}:
            self.by_path.setdefault(node.path, []).append(node.key)

    def add_edge(self, edge: Edge) -> None:
        if edge.relation in SKIP_RELATIONS or edge.source == edge.target:
            return
        self.incoming.setdefault(edge.target, []).append(edge)
        self.outgoing.setdefault(edge.source, []).append(edge)

    @classmethod
    def from_graph_data(cls, data: Any) -> ImpactGraph:
        """From a built ``GraphData`` (tests and in-process callers)."""
        graph = cls()
        for key, spec in data.nodes.items():
            component = spec.attributes.get("component_type")
            graph.add_node(
                Node(
                    key,
                    spec.kind,
                    str(component) if component else None,
                    spec.label,
                    spec.path,
                    spec.start_line,
                )
            )
        for edge in data.edges:
            if edge.target is not None:
                graph.add_edge(
                    Edge(edge.source, edge.target, edge.relation, edge.path, edge.start_line)
                )
        return graph


@dataclass(frozen=True, slots=True)
class Step:
    label: str
    relation: str  # how the previous step depends on this one ("" for the change itself)
    path: str | None
    line: int | None


@dataclass(slots=True)
class Flow:
    key: str
    kind: str
    name: str
    score: float = 0.0
    confidence: str = "direct"
    anchors: dict[str, Step] = field(default_factory=dict)
    causes: list[str] = field(default_factory=list)
    chain: list[Step] = field(default_factory=list)
    findings: int = 0

    @property
    def risk(self) -> str:
        if self.score >= 4.5:
            return "high"
        return "medium" if self.score >= 2.5 else "low"

    def to_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "kind": self.kind,
            "name": self.name,
            "risk": self.risk,
            "score": round(self.score, 2),
            "confidence": self.confidence,
            "anchors": [_step(s) for s in self.anchors.values()][:20],
            "causes": self.causes[:20],
            "chain": [_step(s) for s in self.chain],
            "new_problems_on_path": self.findings,
        }


def _step(step: Step) -> dict[str, Any]:
    return {"label": step.label, "relation": step.relation, "path": step.path, "line": step.line}


def _component(kind: str, key: str) -> str:
    return f"component:sap:{kind}:{key}"


def _seeds(change: SapChange) -> list[str]:
    """Graph nodes a model change starts from (the fact itself and the artefact that owns it)."""
    kind, key = change.kind, change.key
    keys = [_component(kind, key)]
    if kind in {"process_step", "process_transition"}:
        process = key.split(":", 1)[0]
        keys += [_component("process", process)]
        if kind == "process_transition":
            keys.insert(0, _component("process_step", ":".join(key.split(":")[:2])))
    elif kind in {"integration_item", "integration_attribute"}:
        keys.append(_component("integration_object", key.split(":", 1)[0]))
    elif kind == "solr_property":
        keys.append(_component("solr_indexed_type", key.split(":", 1)[0]))
    elif kind == "trigger":
        keys.append(_component("cron_job", key))
    elif kind in {"item_attribute", "item_type"}:
        owner = key.split(".", 1)[0]
        keys += [_component("itemtype", owner), f"external:sap-type:{owner}"]
    elif kind == "relation":
        for side in (change.before or change.after or "").split("->"):
            owner = side.split("(", 1)[0]
            if owner:
                keys += [_component("itemtype", owner), f"external:sap-type:{owner}"]
    elif kind == "enum_value":
        keys.append(_component("enumtype", key.split(".", 1)[0]))
    elif kind == "bean":
        keys = [_component("spring_bean", key)]
    elif kind == "bean_alias":
        keys = [_component("spring_alias", key), _component("spring_bean", change.after or "")]
    elif kind == "dto_property":
        keys = [_component("dto", key.rsplit(".", 1)[0])]
    elif kind == "config_key":
        keys = [_component("config_key", key.split("@", 1)[0])]
    return keys


def _change_flow(change: SapChange) -> tuple[str, str, str] | None:
    """A changed or removed anchor is itself a flow, even when the head no longer has it."""
    kind, key = change.kind, change.key
    if kind in {"process", "process_step", "process_transition"}:
        name = key.split(":", 1)[0]
        return f"process:{name}", "Business process", name
    if kind in {"occ_endpoint", "web_endpoint"}:
        signature = change.before or change.after or ""
        controller = signature.split(".", 1)[0] or key
        return f"api:{controller}", ANCHORS[kind], f"{controller} endpoints"
    if kind in {"integration_object", "integration_item", "integration_attribute"}:
        name = key.split(":", 1)[0]
        return f"integration:{name}", "Integration", name
    if kind == "cron_job":
        signature = change.before or change.after or ""
        job = next((p[4:] for p in signature.split(";") if p.startswith("job=")), "")
        return (f"job:{job}", "Scheduled job", job) if job else None
    if kind in {"solr_indexed_type", "solr_property"}:
        name = key.split(":", 1)[0]
        return f"search:{name}", "Search", name
    return None


class _Assessor:
    def __init__(self, graph: ImpactGraph, findings: Iterable[tuple[str, str]]) -> None:
        self.graph = graph
        self.flows: dict[str, Flow] = {}
        self.severe: dict[str, int] = {}
        for path, severity in findings:
            if severity in _SEVERE:
                self.severe[path] = self.severe.get(path, 0) + 1

    def flow_of(self, node: Node) -> tuple[str, str, str]:
        """Group an anchor: channels and streams under their integration object, endpoints under
        their controller, cron jobs under their job."""
        current = node
        for _ in range(3):
            nxt = next(
                (
                    self.graph.nodes[e.target]
                    for e in self.graph.outgoing.get(current.key, [])
                    if e.relation in _FLOW_FORWARD and e.target in self.graph.nodes
                ),
                None,
            )
            if nxt is None or current.component_type in {"integration_object", "job"}:
                break
            current = nxt
        component = current.component_type or current.kind
        if node.component_type in {"occ_endpoint", "web_endpoint"}:
            controller = current.label.rsplit(".", 1)[-1] if current is not node else "API"
            return f"api:{controller}", ANCHORS[node.component_type], f"{controller} endpoints"
        if component == "integration_object" or node.component_type in {
            "outbound_channel",
            "outbound_stream",
        }:
            return f"integration:{current.label}", "Integration", current.label
        if component == "job" or node.component_type == "cron_job":
            return f"job:{current.label}", "Scheduled job", current.label
        kind = ANCHORS.get(node.component_type or "", "Business artefact")
        prefix = {"process": "process", "solr_indexed_type": "search"}.get(
            node.component_type or "", "anchor"
        )
        return f"{prefix}:{node.label}", kind, node.label

    def record(
        self,
        key: str,
        kind: str,
        name: str,
        weight: float,
        hops: int,
        inferred: bool,
        cause: str,
        chain: list[Step],
        anchor: Step | None,
    ) -> None:
        flow = self.flows.setdefault(key, Flow(key, kind, name))
        decay = 1.0 if hops <= 3 else 0.8 if hops <= 5 else 0.6
        findings = sum(self.severe.get(s.path or "", 0) for s in chain)
        score = weight * decay + min(findings, 3) * 0.5
        if anchor is not None:
            flow.anchors.setdefault(anchor.label, anchor)
        if cause not in flow.causes:
            flow.causes.append(cause)
        better = score > flow.score or (
            score == flow.score and not inferred and flow.confidence == "inferred"
        )
        if better:
            flow.score = score
            flow.chain = chain
            flow.findings = findings
            flow.confidence = "inferred" if inferred else "direct"

    def walk(self, seeds: list[str], weight: float, cause: str, first: Step) -> bool:
        """Breadth-first over "who depends on this"; True when any anchor was reached.

        The first seed is the changed artefact itself; later seeds are what owns it (the item
        type of an attribute, the process of a step) and appear in the chain as "part of".
        """
        reached = False
        queue: deque[tuple[str, int, bool, tuple[Step, ...]]] = deque()
        seen: set[str] = set()
        for index, seed in enumerate(seeds):
            if seed in self.graph.nodes and seed not in seen:
                seen.add(seed)
                node = self.graph.nodes[seed]
                chain: tuple[Step, ...] = (first,)
                if index > 0:
                    chain = (first, Step(_describe(node), "part of", node.path, node.line))
                queue.append((seed, 0, False, chain))
        visits = 0
        while queue and visits < MAX_VISITS:
            key, depth, inferred, chain = queue.popleft()
            visits += 1
            node = self.graph.nodes[key]
            if node.component_type in ANCHORS:
                flow_key, kind, name = self.flow_of(node)
                anchor = Step(
                    f"{KIND_LABELS.get(node.component_type, node.component_type)} {node.label}",
                    "",
                    node.path,
                    node.line,
                )
                self.record(
                    flow_key, kind, name, weight, depth, inferred, cause, list(chain), anchor
                )
                reached = True
            if depth >= MAX_DEPTH:
                continue
            neighbours: list[tuple[str, str, str | None, int | None]] = [
                (e.source, e.relation, e.path, e.line) for e in self.graph.incoming.get(key, [])
            ]
            if node.path and node.kind in {"file", "type"}:  # a class and the file it is in
                neighbours += [
                    (k, "same file", node.path, None) for k in self.graph.by_path.get(node.path, [])
                ]
            for source, relation, path, line in neighbours:
                if source in seen or source not in self.graph.nodes:
                    continue
                seen.add(source)
                target = self.graph.nodes[source]
                step = Step(_describe(target), relation, path, line)
                queue.append(
                    (source, depth + 1, inferred or relation in CODE_RELATIONS, (*chain, step))
                )
        return reached


def _describe(node: Node) -> str:
    if node.component_type:
        label = KIND_LABELS.get(node.component_type) or {
            "spring_bean": "Spring bean",
            "spring_alias": "Bean alias",
            "itemtype": "Item type",
            "enumtype": "Enum type",
            "dto": "Data or DTO",
        }.get(node.component_type, node.component_type.replace("_", " ").capitalize())
        return f"{label} {node.label}"
    if node.kind == "type":
        return f"Class {node.label}"
    if node.kind == "file":
        return f"File {node.path or node.label}"
    return node.label


def assess(
    changes: list[SapChange],
    changed_paths: Iterable[str],
    graph: ImpactGraph,
    new_findings: Iterable[tuple[str, str]] = (),
) -> dict[str, Any]:
    """The business impact of a change (stored on reviews as ``changes.impact``)."""
    assessor = _Assessor(graph, new_findings)
    unreached: list[str] = []
    not_visible: set[str] = set()
    for change in changes:
        weight = _WEIGHTS.get((change.kind, change.change), 1.0)
        first = Step(change.label, "", change.path, change.line)
        direct = _change_flow(change)
        reached = False
        if direct is not None and change.change != "added":
            key, kind, name = direct
            assessor.record(key, kind, name, weight, 0, False, change.label, [first], None)
            reached = True
        reached = assessor.walk(_seeds(change), weight, change.label, first) or reached
        if not reached:
            unreached.append(change.label)
        if change.kind in {"item_attribute", "item_type", "relation", "enum_value"}:
            not_visible.add(
                "Code that uses the generated model classes (for example OrderModel) is not in the "
                "source, so callers that only reach a type through them are not visible."
            )
        if change.kind == "config_key":
            not_visible.add(
                "Configuration read with keys built at runtime, or overridden per environment, "
                "is not visible."
            )
    for path in sorted(set(changed_paths)):
        if not path.endswith(".java"):
            continue
        nodes = [k for k in graph.by_path.get(path, []) if graph.nodes[k].kind == "type"]
        name = path.rsplit("/", 1)[-1]
        first = Step(f"Code changed in {name}", "", path, None)
        if not nodes:
            not_visible.add("Some changed Java files have no classes in the dependency map.")
            continue
        if not assessor.walk(nodes, CODE_CHANGE_WEIGHT, f"Code changed in {name}", first):
            unreached.append(f"Code changed in {name}")
    flows = sorted(assessor.flows.values(), key=lambda f: (-f.score, f.kind, f.name))[:MAX_FLOWS]
    counts = {"high": 0, "medium": 0, "low": 0}
    for flow in flows:
        counts[flow.risk] += 1
    return {
        "version": IMPACT_VERSION,
        "weights": "provisional: reviewed by an SAP Commerce expert before any merge gate",
        "counts": counts,
        "flows": [f.to_json() for f in flows],
        "unreached": unreached[:50],
        "not_visible": sorted(not_visible),
    }


def brief(impact: dict[str, Any] | None) -> dict[str, Any] | None:
    """What a review's result keeps for the summary comment."""
    if impact is None:
        return None
    return {
        "counts": impact["counts"],
        "top": [
            {"name": f["name"], "kind": f["kind"], "risk": f["risk"], "confidence": f["confidence"]}
            for f in impact["flows"][:5]
        ],
        "unreached": len(impact["unreached"]),
    }
