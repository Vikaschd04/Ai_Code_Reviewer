"""SAP Commerce model v2 (P13 S2; plan PR_REVIEW_CONNECTOR.md §5.2 B).

A typed inventory of the SAP artefacts that business flows run through. It is read from the
upload as data and never executed:

| Area | Read from |
|---|---|
| Type system | ``*-items.xml``: item types, attributes, relations, enum values |
| Spring | ``*spring*.xml``: beans, aliases |
| Business processes | process definition XML (root ``<process>``): steps and transitions |
| Jobs | ImpEx: ``ServicelayerJob``, cron jobs, triggers |
| Integrations | ImpEx: integration objects, items, attributes, outbound channels and sync streams |
| Search | ImpEx: Solr indexed types and properties |
| OCC and storefront | Java: controller request mappings; ``*-beans.xml`` data and DTO fields |
| Events | Java: event classes, listeners and publishers |
| Configuration | ``*.properties`` keys, never values; Java configuration reads |

Each **fact** has a stable id (``kind:key``), a **signature** (what a change compares) and file:line
evidence. Each **link** is a relation the impact engine (S3) can traverse.

The difference between the model of a pull request's merge base and its head is the **change
model** (``diff_models``). Examples:
- "Item attribute Order.deliveryInstructions removed";
- "Bean alias checkoutService now points to customCheckoutService";
- "Process transition order-process:checkFraud:OK now goes to sendOrderToERP".

Configuration values are never stored. A changed value is detected through a short hash, except
for keys that look like secrets, which are compared by presence only.
"""

from __future__ import annotations

import hashlib
import posixpath
import re
from dataclasses import dataclass, field
from typing import Any

from crp_analysis.frameworks import xmlsafe

MODEL_VERSION = "crp-sap-model-v1"
MAX_FACTS = 60_000
MAX_CHANGES = 500

KIND_LABELS = {
    "item_type": "Item type",
    "item_attribute": "Item attribute",
    "relation": "Relation",
    "enum_value": "Enum value",
    "bean": "Spring bean",
    "bean_alias": "Bean alias",
    "process": "Business process",
    "process_step": "Process step",
    "process_transition": "Process transition",
    "job": "Job",
    "cron_job": "Cron job",
    "trigger": "Cron schedule",
    "event": "Event",
    "listener": "Event listener",
    "occ_endpoint": "OCC endpoint",
    "web_endpoint": "Storefront endpoint",
    "dto_property": "Data or DTO field",
    "integration_object": "Integration object",
    "integration_item": "Integration object item",
    "integration_attribute": "Integration attribute",
    "outbound_channel": "Outbound channel",
    "outbound_stream": "Outbound sync stream",
    "solr_indexed_type": "Solr indexed type",
    "solr_property": "Solr indexed property",
    "config_key": "Configuration property",
}
AREAS = {
    "item_type": "Type system",
    "item_attribute": "Type system",
    "relation": "Type system",
    "enum_value": "Type system",
    "bean": "Spring wiring",
    "bean_alias": "Spring wiring",
    "process": "Business processes",
    "process_step": "Business processes",
    "process_transition": "Business processes",
    "job": "Jobs",
    "cron_job": "Jobs",
    "trigger": "Jobs",
    "event": "Events",
    "listener": "Events",
    "occ_endpoint": "APIs",
    "web_endpoint": "APIs",
    "dto_property": "APIs",
    "integration_object": "Integrations",
    "integration_item": "Integrations",
    "integration_attribute": "Integrations",
    "outbound_channel": "Integrations",
    "outbound_stream": "Integrations",
    "solr_indexed_type": "Search",
    "solr_property": "Search",
    "config_key": "Configuration",
}

_SECRET_KEY = re.compile(
    r"pass(word|wd)?|secret|token|api[._-]?key|credential|private[._-]?key", re.I
)
_USERINFO = re.compile(r"://[^/\s:@]+:[^/\s@]+@")  # a URL with a user and password
_IMPEX_HEADER = re.compile(
    r"^\s*(INSERT_UPDATE|INSERT|UPDATE|REMOVE)\s+([A-Za-z_][A-Za-z0-9_]*)\s*(;.*)?$", re.I
)
_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.M)
_CLASS = re.compile(
    r"\bclass\s+(\w+)\s*(?:<[^>{]*>)?\s*(?:extends\s+([\w.]+)\s*(?:<\s*([\w.]+)[^>]*>)?)?"
)
_PUBLISH = re.compile(r"publishEvent\s*\(\s*new\s+(\w+)\s*\(")
_START_PROCESS = re.compile(r"\b(?:createProcess|startProcess)\s*\(\s*[^,;]+?,\s*\"([\w.\-]+)\"")
_CONFIG_READ = re.compile(
    r"(?:\bget(?:String|Int|Integer|Boolean|Long|Double|Float|BigDecimal|List)"
    r"|Config\.getParameter|Config\.getString|Config\.getInt|Config\.getBoolean)"
    r"\s*\(\s*\"([\w.\-]+)\""
)
_VALUE_ANNOTATION = re.compile(r"@Value\s*\(\s*\"\$\{([\w.\-]+)")
_MAPPING = re.compile(r"@(Request|Get|Post|Put|Delete|Patch)Mapping\b\s*(\(([^)]*)\))?")
_MAPPING_PATH = re.compile(r"(?:value|path)\s*=\s*\{?\s*\"([^\"]*)\"|^\s*\{?\s*\"([^\"]*)\"")
_MAPPING_METHOD = re.compile(r"RequestMethod\.(\w+)")
_METHOD = re.compile(
    r"^\s*(?:public|protected)\s+(?:[\w<>\[\],.?\s]+?\s)?([\w<>\[\],.?]+)\s+(\w+)\s*\("
)
_PROPERTY = re.compile(r"^\s*([^#!\s][^=:\s]*)\s*[=:\s]\s*(.*)$")


@dataclass(frozen=True, slots=True)
class Fact:
    kind: str
    key: str
    signature: str
    path: str
    line: int | None

    @property
    def id(self) -> str:
        return f"{self.kind}:{self.key}"


@dataclass(frozen=True, slots=True)
class Link:
    """``source`` and ``target`` are (kind, key): a fact kind, or ``bean``, ``type``, ``java``
    (fully qualified class) or ``event_name`` (a simple class name resolved later)."""

    source: tuple[str, str]
    relation: str
    target: tuple[str, str]
    path: str
    line: int | None


@dataclass(slots=True)
class SapModel:
    facts: dict[str, Fact] = field(default_factory=dict)
    links: list[Link] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    truncated: bool = False

    def add(self, kind: str, key: str, signature: str, path: str, line: int | None) -> None:
        if not key:
            return
        fact = Fact(kind, key[:400], signature[:400], path, line)
        if fact.id in self.facts:
            return  # the first definition counts (later ones are overrides Spring may apply)
        if len(self.facts) >= MAX_FACTS:
            self.truncated = True
            return
        self.facts[fact.id] = fact

    def link(
        self,
        source: tuple[str, str],
        relation: str,
        target: tuple[str, str],
        path: str,
        line: int | None,
    ) -> None:
        if source[1] and target[1]:
            self.links.append(Link(source, relation, target, path, line))

    def count(self, kind: str) -> int:
        return sum(1 for f in self.facts.values() if f.kind == kind)

    def to_json(self) -> dict[str, Any]:
        """Compact form stored with the graph build (diagnostics ``sap_model``)."""
        return {
            "version": MODEL_VERSION,
            "truncated": self.truncated,
            "facts": {fid: [f.signature, f.path, f.line] for fid, f in sorted(self.facts.items())},
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> SapModel:
        model = cls(truncated=bool(data.get("truncated")))
        raw = data.get("facts")
        for fid, value in (raw if isinstance(raw, dict) else {}).items():
            kind, _, key = str(fid).partition(":")
            if not key or not isinstance(value, list) or len(value) != 3:
                continue
            signature, path, line = value
            model.facts[str(fid)] = Fact(
                kind, key, str(signature), str(path), int(line) if line is not None else None
            )
        return model


# -- building the model ----------------------------------------------------------------------------


def is_model_file(path: str) -> bool:
    """Files the model reads beyond the P04 pack's (process XML, beans.xml, properties)."""
    name = posixpath.basename(path)
    return (
        name.endswith("-beans.xml")
        or (name.endswith(".xml") and "process" in name)
        or (name.endswith(".properties") and _config_properties(path))
    )


def _config_properties(path: str) -> bool:
    """Platform and extension configuration, not message bundles."""
    name = posixpath.basename(path)
    if (
        "/localization/" in path
        or "/messages/" in path
        or re.search(r"_[a-z]{2}(_[A-Z]{2})?\.", name)
    ):
        return False
    return name in {"project.properties", "local.properties"} or "/config/" in path


def build_model(texts: dict[str, str]) -> SapModel:
    model = SapModel()
    builder = _Builder(model, texts)
    builder.run()
    return model


class _Builder:
    def __init__(self, model: SapModel, texts: dict[str, str]) -> None:
        self.model = model
        self.texts = texts
        self.lines = {p: t.splitlines() for p, t in texts.items()}

    def xml(self, path: str) -> xmlsafe.Element | None:
        try:
            return xmlsafe.parse(self.texts[path])
        except ValueError as exc:
            self.model.notes.append(f"{path}: not parsed ({exc})")
            return None

    def run(self) -> None:
        for path in sorted(self.texts):
            name = posixpath.basename(path)
            if name.endswith("-items.xml"):
                self.items(path)
            elif name.endswith("-beans.xml"):
                self.data_beans(path)
            elif name.endswith(".xml") and "spring" in name:
                self.spring(path)
            elif name.endswith(".xml") and "process" in name:
                self.process(path)
            elif name.endswith(".impex"):
                self.impex(path)
            elif name.endswith(".properties") and _config_properties(path):
                self.properties(path)
        for path in sorted(p for p in self.texts if p.endswith(".java")):
            self.java(path)

    # type system

    def items(self, path: str) -> None:
        root = self.xml(path)
        if root is None:
            return
        for element in root.iter("itemtype"):
            code = element.attrs.get("code", "")
            if element.attrs.get("autocreate", "true").lower() != "false":
                deployment = element.find("deployment")
                table = deployment.attrs.get("table", "") if deployment else ""
                typecode = deployment.attrs.get("typecode", "") if deployment else ""
                signature = (
                    f"extends={element.attrs.get('extends', '')};table={table};typecode={typecode}"
                )
                self.model.add("item_type", code, signature, path, element.line)
            for attribute in element.iter("attribute"):
                qualifier = attribute.attrs.get("qualifier")
                if not code or not qualifier:
                    continue
                persistence = attribute.find("persistence")
                modifiers = attribute.find("modifiers")
                signature = ";".join(
                    [
                        f"type={attribute.attrs.get('type', '')}",
                        f"persistence={persistence.attrs.get('type', '') if persistence else ''}",
                        "modifiers="
                        + ",".join(
                            f"{k}={v}"
                            for k, v in sorted((modifiers.attrs if modifiers else {}).items())
                        ),
                    ]
                )
                self.model.add(
                    "item_attribute", f"{code}.{qualifier}", signature, path, attribute.line
                )
        for relation in root.iter("relation"):
            source, target = relation.find("sourceElement"), relation.find("targetElement")
            if source is None or target is None:
                continue
            signature = (
                f"{source.attrs.get('type', '')}({source.attrs.get('cardinality', '')})->"
                f"{target.attrs.get('type', '')}({target.attrs.get('cardinality', '')})"
            )
            self.model.add(
                "relation", relation.attrs.get("code", ""), signature, path, relation.line
            )
        for enum in root.iter("enumtype"):
            code = enum.attrs.get("code", "")
            for value in enum.iter("value"):
                if code and value.attrs.get("code"):
                    self.model.add(
                        "enum_value", f"{code}.{value.attrs['code']}", "", path, value.line
                    )

    # Spring

    def spring(self, path: str) -> None:
        root = self.xml(path)
        if root is None:
            return
        for element in root.iter("bean"):
            bean_id = element.attrs.get("id") or element.attrs.get("name") or ""
            signature = (
                f"class={element.attrs.get('class', '')};parent={element.attrs.get('parent', '')}"
            )
            self.model.add("bean", bean_id, signature, path, element.line)
            for prop in element.children:
                if prop.tag != "property":
                    continue
                value = prop.attrs.get("value", "")
                name = prop.attrs.get("name", "")
                if name == "resource" and value.endswith(".xml") and "process" in value:
                    target = posixpath.basename(value)
                    self.model.link(
                        ("bean", bean_id),
                        "defines_process",
                        ("process_file", target),
                        path,
                        prop.line,
                    )
                elif name.lower().endswith("processdefinitionname") or name.lower().endswith(
                    "processcode"
                ):
                    self.model.link(
                        ("bean", bean_id), "starts_process", ("process", value), path, prop.line
                    )
        for element in root.iter("alias"):
            name, alias = element.attrs.get("name", ""), element.attrs.get("alias", "")
            if name and alias:
                self.model.add("bean_alias", alias, name, path, element.line)

    # business processes

    def process(self, path: str) -> None:
        root = self.xml(path)
        if root is None or root.tag != "process":
            return
        name = root.attrs.get("name") or posixpath.basename(path).removesuffix(".xml")
        signature = (
            f"start={root.attrs.get('start', '')};class={root.attrs.get('processClass', '')}"
        )
        self.model.add("process", name, signature, path, root.line)
        for node in root.children:
            step_id = node.attrs.get("id")
            if not step_id:
                continue
            step = f"{name}:{step_id}"
            bean = node.attrs.get("bean", "")
            if node.tag == "end":
                detail = f"end;state={node.attrs.get('state', '')}"
            elif node.tag == "wait":
                event = node.child_text("event") or ""
                detail = f"wait;event={event}"
            else:
                detail = f"{node.tag};bean={bean}"
            self.model.add("process_step", step, detail, path, node.line)
            self.model.link(("process", name), "has_step", ("process_step", step), path, node.line)
            if bean:
                self.model.link(
                    ("process_step", step), "runs_bean", ("bean", bean), path, node.line
                )
            if then := node.attrs.get("then"):
                self._transition(name, step_id, "then", then, path, node.line)
            for transition in node.iter("transition"):
                target = transition.attrs.get("to")
                if target:
                    self._transition(
                        name,
                        step_id,
                        transition.attrs.get("name", "?"),
                        target,
                        path,
                        transition.line,
                    )
            for case in node.iter("choice"):
                target = case.attrs.get("then")
                if target:
                    self._transition(
                        name, step_id, case.attrs.get("id", "?"), target, path, case.line
                    )

    def _transition(
        self, process: str, step: str, label: str, target: str, path: str, line: int
    ) -> None:
        self.model.add("process_transition", f"{process}:{step}:{label}", target, path, line)
        self.model.link(
            ("process_step", f"{process}:{step}"),
            "transition",
            ("process_step", f"{process}:{target}"),
            path,
            line,
        )

    # ImpEx

    def impex(self, path: str) -> None:
        header: list[str] = []
        header_type = ""
        for number, raw in enumerate(self.lines.get(path, []), 1):
            stripped = raw.strip()
            if not stripped or stripped.startswith(("#", "$", '"#')):
                continue
            match = _IMPEX_HEADER.match(stripped)
            if match:
                header_type = match.group(2)
                header = [_column(c) for c in _cells(stripped)]
                if match.group(1).upper() == "REMOVE":
                    header_type = ""  # removals delete data; they define nothing
                continue
            if not header_type or not stripped.startswith(";"):
                continue
            cells = _cells(stripped)
            row = {
                header[i]: cells[i].strip()
                for i in range(1, min(len(header), len(cells)))
                if header[i]
            }
            self._impex_row(header_type, row, path, number)

    def _impex_row(self, header: str, row: dict[str, str], path: str, line: int) -> None:
        add, link = self.model.add, self.model.link
        if header.endswith("Job") and "springId" in row:
            add("job", row.get("code", ""), row["springId"], path, line)
            link(("job", row.get("code", "")), "runs_bean", ("bean", row["springId"]), path, line)
        elif header.endswith("CronJob") and row.get("code"):
            add("cron_job", row["code"], f"type={header};job={row.get('job', '')}", path, line)
            link(("cron_job", row["code"]), "runs_job", ("job", row.get("job", "")), path, line)
        elif header == "Trigger" and row.get("cronjob"):
            add("trigger", row["cronjob"], row.get("cronExpression", ""), path, line)
            link(("trigger", row["cronjob"]), "schedules", ("cron_job", row["cronjob"]), path, line)
        elif header == "IntegrationObject" and row.get("code"):
            add("integration_object", row["code"], "", path, line)
        elif header == "IntegrationObjectItem" and row.get("integrationObject") and row.get("code"):
            key = f"{row['integrationObject']}:{row['code']}"
            add("integration_item", key, row.get("type", ""), path, line)
            link(
                ("integration_object", row["integrationObject"]),
                "has_item",
                ("integration_item", key),
                path,
                line,
            )
            link(
                ("integration_item", key), "exposes_type", ("type", row.get("type", "")), path, line
            )
        elif header == "IntegrationObjectItemAttribute" and row.get("integrationObjectItem"):
            item = row["integrationObjectItem"]
            key = f"{item}:{row.get('attributeName', '')}"
            descriptor = row.get("attributeDescriptor", "")
            add("integration_attribute", key, descriptor, path, line)
            link(
                ("integration_item", item),
                "has_attribute",
                ("integration_attribute", key),
                path,
                line,
            )
            if ":" in descriptor:
                owner, _, qualifier = descriptor.partition(":")
                link(
                    ("integration_attribute", key),
                    "exposes_attribute",
                    ("item_attribute", f"{owner}.{qualifier}"),
                    path,
                    line,
                )
        elif header == "OutboundChannelConfiguration" and row.get("code"):
            io = row.get("integrationObject", "")
            add(
                "outbound_channel",
                row["code"],
                f"integrationObject={io};destination={row.get('destination', '')}",
                path,
                line,
            )
            link(("outbound_channel", row["code"]), "sends", ("integration_object", io), path, line)
        elif header == "OutboundSyncStreamConfiguration" and row.get("streamId"):
            channel = row.get("outboundChannelConfiguration", "")
            item_type = row.get("itemTypeForStream", "")
            add(
                "outbound_stream",
                row["streamId"],
                f"channel={channel};type={item_type}",
                path,
                line,
            )
            link(
                ("outbound_stream", row["streamId"]),
                "streams_through",
                ("outbound_channel", channel),
                path,
                line,
            )
            link(
                ("outbound_stream", row["streamId"]),
                "streams_type",
                ("type", item_type),
                path,
                line,
            )
        elif header == "SolrIndexedType" and row.get("identifier"):
            add("solr_indexed_type", row["identifier"], row.get("type", ""), path, line)
            link(
                ("solr_indexed_type", row["identifier"]),
                "indexes_type",
                ("type", row.get("type", "")),
                path,
                line,
            )
        elif header == "SolrIndexedProperty" and row.get("solrIndexedType") and row.get("name"):
            key = f"{row['solrIndexedType']}:{row['name']}"
            provider = row.get("fieldValueProvider", "")
            parameter = row.get("valueProviderParameter", "")
            signature = f"type={row.get('type', '')};provider={provider};parameter={parameter}"
            add("solr_property", key, signature, path, line)
            link(
                ("solr_indexed_type", row["solrIndexedType"]),
                "has_property",
                ("solr_property", key),
                path,
                line,
            )
            if provider:
                link(("solr_property", key), "value_provider", ("bean", provider), path, line)

    # data and DTO beans (*-beans.xml)

    def data_beans(self, path: str) -> None:
        root = self.xml(path)
        if root is None:
            return
        for bean in root.iter("bean"):
            owner = bean.attrs.get("class", "")
            for prop in bean.iter("property"):
                if owner and prop.attrs.get("name"):
                    self.model.add(
                        "dto_property",
                        f"{owner}.{prop.attrs['name']}",
                        prop.attrs.get("type", ""),
                        path,
                        prop.line,
                    )

    # configuration

    def properties(self, path: str) -> None:
        continued = False
        for number, raw in enumerate(self.lines.get(path, []), 1):
            if continued:
                continued = raw.rstrip().endswith("\\")
                continue
            match = _PROPERTY.match(raw)
            if not match:
                continue
            key, value = match.group(1).strip(), match.group(2).strip()
            continued = raw.rstrip().endswith("\\")
            secret = bool(_SECRET_KEY.search(key) or _USERINFO.search(value))
            signature = "" if secret else hashlib.sha256(value.encode()).hexdigest()[:16]
            self.model.add("config_key", f"{key}@{path}", signature, path, number)

    # Java

    def java(self, path: str) -> None:
        text = self.texts[path]
        package = _PACKAGE.search(text)
        prefix = f"{package.group(1)}." if package else ""
        current = ""
        controller = False
        base_path = ""
        pending: list[tuple[str, str, int]] = []  # (http method, path, line) waiting for a method
        rest = "@RestController" in text
        is_controller = rest or "@Controller" in text
        occ = rest or bool(re.search(r"occ|webservices|/v2/", path))
        for number, line in _logical_lines(self.lines[path]):
            if (match := _CLASS.search(line)) and not current and not line.startswith("@"):
                current = prefix + match.group(1)
                parent, generic = match.group(2) or "", match.group(3) or ""
                if parent.endswith("AbstractEventListener") and generic:
                    event = generic.rsplit(".", 1)[-1]
                    self.model.add("listener", current, event, path, number)
                    self.model.link(
                        ("java", current), "listens_to", ("event_name", event), path, number
                    )
                elif parent.endswith("Event") and not parent.endswith("Listener"):
                    self.model.add("event", current, parent.rsplit(".", 1)[-1], path, number)
                controller = is_controller
                base_path = pending[-1][1] if pending and controller else ""
                pending = []
                continue
            if mapping := _MAPPING.search(line):
                verb, args = mapping.group(1), mapping.group(3) or ""
                found = _MAPPING_PATH.search(args)
                route = (found.group(1) or found.group(2) or "") if found else ""
                if verb == "Request":
                    methods = _MAPPING_METHOD.findall(args)
                    verb = methods[0] if methods else "ANY"
                pending.append((verb.upper(), route, number))
                continue
            if current and controller and pending and (method := _METHOD.match(line)):
                returns, name = method.group(1), method.group(2)
                kind = "occ_endpoint" if occ else "web_endpoint"
                dto = next(
                    (
                        w
                        for w in reversed(re.findall(r"\w+", returns))
                        if w.endswith(("WsDTO", "Data"))
                    ),
                    None,
                )
                for verb, route, at in pending:
                    full = "/" + "/".join(s for s in f"{base_path}/{route}".split("/") if s)
                    key = f"{verb} {full}"
                    self.model.add(
                        kind, key, f"{current.rsplit('.', 1)[-1]}.{name}->{returns}", path, at
                    )
                    self.model.link((kind, key), "handled_by", ("java", current), path, at)
                    if dto:
                        self.model.link((kind, key), "returns", ("dto_class", dto), path, at)
                pending = []
            elif pending and not line.startswith("@"):
                pending = []
        source = ("java", current or prefix + posixpath.basename(path).removesuffix(".java"))
        seen: set[tuple[str, str]] = set()
        for pattern, relation, kind in (
            (_PUBLISH, "publishes", "event_name"),
            (_START_PROCESS, "starts_process", "process"),
            (_CONFIG_READ, "reads_property", "config_name"),
            (_VALUE_ANNOTATION, "reads_property", "config_name"),
        ):
            for match in pattern.finditer(text):
                value = match.group(1)
                if kind == "config_name" and "." not in value:
                    continue  # getString("name") on JSON or JDBC is not configuration
                if (relation, value) in seen:
                    continue
                seen.add((relation, value))
                number = text.count("\n", 0, match.start()) + 1
                self.model.link(source, relation, (kind, value), path, number)


def _logical_lines(lines: list[str]) -> list[tuple[int, str]]:
    """Source lines without comments; an annotation spanning lines is joined into one."""
    result: list[tuple[int, str]] = []
    buffer, start, depth = "", 0, 0
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not buffer and (not line or line.startswith(("//", "*", "/*"))):
            continue
        if buffer:
            buffer += " " + line
        else:
            buffer, start = line, number
        depth += line.count("(") - line.count(")")
        if buffer.startswith("@") and depth > 0:
            continue
        result.append((start, buffer))
        buffer, depth = "", 0
    if buffer:
        result.append((start, buffer))
    return result


def _cells(line: str) -> list[str]:
    """Split an ImpEx line on ``;`` outside double quotes ("" is an escaped quote)."""
    cells, current, quoted = [], [], False
    index = 0
    while index < len(line):
        char = line[index]
        if char == '"':
            if quoted and index + 1 < len(line) and line[index + 1] == '"':
                current.append('"')
                index += 1
            else:
                quoted = not quoted
        elif char == ";" and not quoted:
            cells.append("".join(current))
            current = []
        else:
            current.append(char)
        index += 1
    cells.append("".join(current))
    return cells


def _column(cell: str) -> str:
    """``job(code)[unique=true]`` -> ``job``; macros and the header type cell become ""."""
    name = cell.strip().split("[", 1)[0].split("(", 1)[0].strip()
    return "" if name.startswith("$") or " " in name else name


# -- the change model ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SapChange:
    kind: str
    key: str
    change: str  # added | removed | changed
    before: str | None
    after: str | None
    path: str
    line: int | None

    @property
    def label(self) -> str:
        what = KIND_LABELS.get(self.kind, self.kind)
        name = self.key.split("@", 1)[0] if self.kind == "config_key" else self.key
        if self.change == "changed":
            if self.kind == "config_key":
                return f"{what} {name}: value changed"
            if self.kind == "bean_alias":
                return f"{what} {name} now points to {self.after}"
            if self.kind == "process_transition":
                return f"{what} {name} now goes to {self.after}"
            return f"{what} {name} changed ({self.before or '—'} → {self.after or '—'})"
        return f"{what} {name} {self.change}"

    def to_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "area": AREAS.get(self.kind, "Other"),
            "key": self.key,
            "change": self.change,
            "before": self.before,
            "after": self.after,
            "path": self.path,
            "line": self.line,
            "label": self.label,
        }


_ORDER = {"removed": 0, "changed": 1, "added": 2}


def diff_models(base: SapModel, head: SapModel) -> list[SapChange]:
    """What the head changes in the SAP model, removals first (they break most)."""
    changes: list[SapChange] = []
    for fid, fact in head.facts.items():
        old = base.facts.get(fid)
        if old is None:
            changes.append(
                SapChange(
                    fact.kind, fact.key, "added", None, fact.signature or None, fact.path, fact.line
                )
            )
        elif old.signature != fact.signature:
            changes.append(
                SapChange(
                    fact.kind,
                    fact.key,
                    "changed",
                    old.signature,
                    fact.signature,
                    fact.path,
                    fact.line,
                )
            )
    for fid, fact in base.facts.items():
        if fid not in head.facts:
            changes.append(
                SapChange(
                    fact.kind,
                    fact.key,
                    "removed",
                    fact.signature or None,
                    None,
                    fact.path,
                    fact.line,
                )
            )
    changes.sort(key=lambda c: (_ORDER[c.change], AREAS.get(c.kind, "~"), c.kind, c.key))
    return changes


def change_summary(base: SapModel | None, head: SapModel | None) -> dict[str, Any] | None:
    """The change model as stored on a review (``changes.sap``), or None without both models."""
    if base is None or head is None:
        return None
    changes = diff_models(base, head)
    by_area: dict[str, dict[str, int]] = {}
    for change in changes:
        area = by_area.setdefault(
            AREAS.get(change.kind, "Other"), {"added": 0, "changed": 0, "removed": 0}
        )
        area[change.change] += 1
    return {
        "version": MODEL_VERSION,
        "count": len(changes),
        "by_area": dict(sorted(by_area.items())),
        "items": [c.to_json() for c in changes[:MAX_CHANGES]],
        "truncated": base.truncated or head.truncated or len(changes) > MAX_CHANGES,
    }
