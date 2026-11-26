"""Registry of product capabilities and their real availability.

The UI renders navigation from this list so future features appear disabled with a reason
instead of as active buttons without a backend. Update an entry only when the capability's
implementation and validation evidence exist.
"""

from __future__ import annotations

from crp_analysis.ai.config import configured, resolve
from crp_analysis.sources.github import resolve_github
from crp_api.schemas import Capability, CapabilityState
from crp_core.config import Settings
from crp_core.secret_box import secret_box

_A = CapabilityState.AVAILABLE

CAPABILITIES: tuple[Capability, ...] = (
    Capability(
        id="readiness",
        label="Service readiness",
        state=_A,
        phase="P00",
        reason="Live checks of PostgreSQL, Temporal, worker and artifact storage",
    ),
    Capability(
        id="workflow_diagnostic",
        label="Workflow diagnostic",
        state=_A,
        phase="P00",
        reason="Runs a real diagnostic workflow; performs no code analysis",
    ),
    Capability(
        id="projects",
        label="Projects",
        state=_A,
        phase="P00",
        reason="Create and list workspace-scoped projects",
    ),
    Capability(
        id="zip_intake",
        label="ZIP upload",
        state=_A,
        phase="P01",
        reason="Streamed, bounded ZIP upload with safe extraction and a frozen manifest",
    ),
    Capability(
        id="local_runner_capture",
        label="Local folder capture",
        state=_A,
        phase="P01",
        reason="crp-runner capture uploads an explicitly selected folder after local exclusions",
    ),
    Capability(
        id="baseline_analysis",
        label="Scans and findings",
        state=_A,
        phase="P01",
        reason="PMD, ESLint, Opengrep (owned rules) and Trivy (offline dependencies/secrets) "
        "with per-file coverage, exact evidence and cross-engine correlation",
    ),
    Capability(
        id="issue_lifecycle",
        label="Issues",
        state=_A,
        phase="P02",
        reason="Durable issues with triage, exceptions with expiry and strict recheck states",
    ),
    Capability(
        id="scan_comparison",
        label="Compare scans",
        state=_A,
        phase="P02",
        reason="New / unchanged / verified-absent / not-rechecked / unknown / rule-obsolete",
    ),
    Capability(
        id="exports",
        label="JSON and SARIF export",
        state=_A,
        phase="P02",
        reason="Schema-validated JSON export and SARIF 2.1.0",
    ),
    Capability(
        id="architecture_graph",
        label="Architecture",
        state=_A,
        phase="P02",
        reason="Snapshot graph of modules, files, types and relations with evidence and "
        "resolved/declared/inferred/unresolved classification; syntax-level only",
    ),
    Capability(
        id="sap_commerce_pack",
        label="SAP Commerce support",
        state=_A,
        phase="P04",
        reason="Experimental: extensions, Spring wiring, item types, ImpEx references and "
        "interceptors mapped from configuration; 9 reviewed rule candidates; versions 2105-2211 "
        "declared in manifest.json or build.number. No SAP build or runtime validation",
    ),
    Capability(
        id="salesforce_pack",
        label="Salesforce support",
        state=_A,
        phase="P04",
        reason="Experimental: packages, Apex, triggers, LWC, objects, Flows and permission sets "
        "mapped from source metadata; 11 PMD Apex rules and a retired-API check. No org "
        "deployment or Apex test execution",
    ),
    Capability(
        id="fix_workbench",
        label="Fix workbench",
        state=_A,
        phase="P05",
        reason="Deterministic fixes for selected findings as editable patches, checked on a copy "
        "(applies, parses, finding gone, no new findings). Project tests and builds are not run",
    ),
)


def capabilities_for(settings: Settings) -> list[Capability]:
    """Static entries plus those whose availability depends on this server's configuration."""
    usable = [c for c in configured(settings) if c.available]
    setup = usable[0] if usable else resolve(settings)
    ai = Capability(
        id="ai_investigation",
        label="AI review",
        state=_A if setup.available else CapabilityState.NOT_CONFIGURED,
        phase="P03",
        reason=(
            "Ask about code and review files with a model; citations are checked against the "
            "upload. Off for each project until a workspace admin switches it on."
            if setup.available
            else "Needs a model provider set up by the server operator"
        ),
    )
    github = resolve_github(settings)
    # Azure DevOps (P13) needs only the server secret that encrypts stored credentials.
    azure = secret_box(settings) is not None
    git = Capability(
        id="git_integration",
        label="Git repositories",
        state=_A if github.app_ready or azure else CapabilityState.NOT_CONFIGURED,
        phase="P06, P13",
        reason=(
            "Connect GitHub or Azure DevOps repositories: reviews of the default branch and pull "
            "requests, compared with the merge base; optional statuses, checks and comments"
            if github.app_ready or azure
            else "Needs a GitHub App or the server secret for Azure DevOps credentials, set up "
            "by the server operator"
        ),
    )
    index = next(i for i, c in enumerate(CAPABILITIES) if c.id == "fix_workbench")
    return [*CAPABILITIES[:index], ai, *CAPABILITIES[index:], git]
