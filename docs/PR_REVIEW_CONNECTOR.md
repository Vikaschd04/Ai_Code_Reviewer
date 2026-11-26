# SAP Commerce pull request review connector (P13) — analysis, architecture and roadmap

Status: **accepted** by the owner on 26 November 2026 (decisions in §8). S0 decisions recorded (evaluation set waits for the pilot); S1 Azure DevOps connector built and tested against a fake ([AZURE_DEVOPS.md](AZURE_DEVOPS.md)), live check pending. S2a SAP model and change model built ([ADR 0029](adr/0029_SAP_COMMERCE_MODEL_AND_CHANGE_MODEL.md)); S3a business impact built ([ADR 0030](adr/0030_SAP_BUSINESS_IMPACT_ENGINE.md)); trial with the owner's own organisation before the pilot ([SANDBOX_TRIAL.md](SANDBOX_TRIAL.md)). Date:
26 November 2026. Owner request (26 November 2026):

> "Upgrade this application for a business requirement, where a project built on SAP Hybris … make
> it a connector where we can connect the project through Git and Azure DevOps where our agents
> review the pull request, analyze the implemented changes, assess the potential impacts on
> existing functionality to identify any risk of breaking dependent business processes,
> integrations or user flows … give a summary of the changes and potential improvements in coding
> standards … validate the changes against the user stories and acceptance criteria … check the
> possibility to connect it with GitHub Copilot for the whole review process … a complete
> roadmap and architecture … making it an industry-standard product."

External facts below were checked on 26 November 2026 and are cited at the end; versions, dates
and previews change, so each phase re-checks them before it starts.

## 1. Summary

refactorX becomes a **pull request reviewer for SAP Commerce (Hybris) projects** on GitHub and
Azure DevOps. For every pull request it:

1. reads the change and the whole repository it lands in (not just the diff);
2. explains **what changed** in plain language;
3. shows **which business processes, integrations and user flows could break**, why, and how
   sure it is, from a model of the SAP Commerce project (types, Spring beans, business
   processes, OCC APIs, integration objects, cron jobs, search, CMS, storefront);
4. checks the change against the **linked user stories and their acceptance criteria** (Azure
   Boards, Jira or GitHub Issues) and says, criterion by criterion, what the code shows;
5. lists **coding-standard problems and improvements** with file and line evidence;
6. posts the result on the pull request (a summary, inline comments and a pass/fail status that
   can block merging) and keeps the full report in the portal.

GitHub Copilot is a **complement, not a competitor**. Copilot code review now runs natively on
GitHub and Azure Repos and reads repository instruction files and MCP servers. refactorX feeds
it SAP-aware standards and its impact and requirement results through those two channels, and
hands fixes to Copilot where GitHub supports it.

Most of the platform already exists (GitHub App reviews, incremental PR analysis, the SAP
Commerce pack, the dependency map, AI agents with grounding checks, fix workspaces, NFR
checkpoints). The new work is:
- an Azure DevOps connector;
- a deeper SAP Commerce model (business processes, integrations, APIs, search, CMS and
  storefront);
- a business-flow catalog with an impact and risk engine;
- requirement connectors with acceptance-criteria verification;
- PR review agents;
- the Copilot integration;
- an evaluation on real pull requests.

## 2. The requirement as capabilities

| # | Capability | Done when (acceptance) |
|---|---|---|
| C1 | **Connect** an SAP Commerce repository on GitHub or Azure DevOps (Services; Server later) | An admin links a repository in the portal without secrets in chat or code; access is least-privilege, revocable and audited |
| C2 | **Review every pull request** automatically (created and updated) | A new or updated PR gets a review of its exact head commit, compared with the merge base, within a measured time; reviews of superseded commits are cancelled |
| C3 | **Summary of changes** | Plain-language summary grouped by SAP artefact (types, beans, processes, APIs, data, configuration, storefront), each point linked to files |
| C4 | **Impact on existing functionality** | A list of affected business processes, integrations and user flows, each with the evidence path (changed file → … → business anchor), a risk level and a confidence level; "not analysed" is stated when the model cannot see it |
| C5 | **Coding standards and improvements** | Findings from the deterministic engines and SAP Commerce rules plus labelled AI suggestions, each citing lines; noise budget per PR; project-level standards profile |
| C6 | **Validation against user stories and acceptance criteria** | Each linked story's criteria get a verdict (shown by the code / partly / not shown / contradicted / cannot be checked statically) with cited evidence; changes not traceable to any story are flagged |
| C7 | **Publication and merge gate** | Summary comment and inline comments on the PR, a status that branch policies or required checks can use; updated in place, never duplicated |
| C8 | **GitHub Copilot integration** | Copilot code review and Copilot agents use refactorX's SAP standards and results; optional hand-off of findings to the Copilot coding agent (GitHub) |
| C9 | **Industry standard** | SSO, tenant isolation, audit, data policy for AI, on-prem option for Azure DevOps Server, measured accuracy on real PRs, documented limits |

## 3. What exists today and the gaps

| Area | Exists (evidence) | Gap for this requirement |
|---|---|---|
| GitHub connection, PR and branch reviews, merge-base comparison, rename-aware lineage, checks and summary comment | P06, ADR 0015 (verified against a fake GitHub; live check needs the owner's App) | Inline review comments by severity budget; requirements; impact section |
| Azure DevOps | — | Whole connector: auth, service hooks, PR iterations, content, statuses, threads, work items |
| Incremental analysis of a PR (changed files, per-file engine cache, new/fixed/unchanged findings) | P06, ADR 0015 | Reused as is |
| SAP Commerce pack: extensions, `localextensions.xml`, Spring XML and annotations, items.xml types/relations/enums, interceptors, ImpEx headers, ServicelayerJob, 8 Opengrep rules, extension cycles | P04, ADR 0013 (experimental, not SME-reviewed) | **Business processes, integration objects, OCC endpoints and DTO mappings, Solr indexing, CMS, cron job triggers, events, promotions, properties/manifest, composable storefront** — the pack says "processes, integrations and CMS: unavailable" today |
| Dependency map and architecture model, impact of changed files (direct, second step, tests) | P02, P10, ADD-A5 | Impact must reach **business anchors** (processes, APIs, integrations, routes), not only files |
| Architecture rules as code, versioned and audited | P10 slice 2, ADR 0019 | Same pattern for the **business-flow catalog** |
| AI agents: bounded tool use, citations checked against the code, labelled hypotheses, per-project model and key (Claude or others) | P03, ADR 0012, ADR 0022, ADR 0026 | New agents: change summary, impact explanation, requirements verifier, standards reviewer |
| Fix workspaces, recipes, AI fix candidates, reviewer summary, dependency upgrades | P08, ADD-A1–A5 | "Fix this finding" from a PR comment opens a workspace on the PR head |
| NFR checkpoints, Fix first, health over time | P12, ADD-A4, ADD-A6 | Shown per PR (what this PR changes in the checkpoints) |
| Requirements (user stories, acceptance criteria) | — | Connectors (Azure Boards, Jira, GitHub Issues), parser, verifier, traceability |
| Copilot | — | MCP server, instruction-file generator, hand-off |
| Build and test of SAP Commerce | P09 Tier 0 only; SAP build profile documented but not run | Compile and unit tests need the customer's licensed SAP Commerce distribution in an isolated sandbox (P09 Tiers 1–2). Until then every review says "source-level, not built or tested" |

## 4. External landscape (checked 26 November 2026)

**Azure DevOps**
- **Pull request events.** Service hooks send `git.pullrequest.created`, `git.pullrequest.updated`
  and `git.pullrequest.merged` to a web hook. The payload carries the PR id. Header values are
  visible to anyone who can see the subscription. Payloads are not signed, so refactorX must
  re-read the PR through the REST API and never trust the payload.
- **Merge gate.** An external service posts a **pull request status** (genre + name) through the
  Status API. A branch policy "status check" can make it required or optional, and can reset it
  on new pushes. A `notApplicable` status exempts a PR. API version 7.1.
- **Work items.** The work items linked to a PR are listed by the pull request work items API.
  Their fields, including `Microsoft.VSTS.Common.AcceptanceCriteria` (Scrum process; Agile and
  CMMI may not have it), come from the work items API.
- **Authentication is changing.**
  - Azure DevOps OAuth takes no new registrations since April 2025 and retires in 2026.
    Microsoft recommends Microsoft Entra ID (OAuth, service principals, managed identities).
  - Global personal access tokens can no longer be created since 15 March 2026 and stop working
    on 1 December 2026. One copy of the announcement mentions a postponement to 27 January 2027;
    check the live announcement before relying on either date.
  - Azure DevOps Server (on premises) is not affected.
  - Plan: Entra service principal or managed identity for Services; organisation-scoped PATs
    only as a fallback; PATs for Server.
- **MCP.** Microsoft's Azure DevOps remote MCP server is generally available (August 2026) for
  work items and pull requests, with Entra sign-in. It can be restricted to read-only.

**GitHub Copilot**
- **Copilot code review on Azure Repos** is generally available since 17 November 2026, billed per
  review through the Azure subscription. Custom instructions can be set at organization, project,
  repository and path level, and a default effort level chosen.
- **Copilot code review on GitHub** reads:
  - `.github/copilot-instructions.md`;
  - path-specific `.github/instructions/*.instructions.md` (`applyTo`);
  - `AGENTS.md`, `CLAUDE.md`, `REVIEW.md` and repository skills.

  It can use MCP servers when relevant. Which branch's instructions apply (base or head) changed
  in 2026; verify before relying on it.
- **Copilot Extensions built as GitHub Apps were sunset on 10 November 2025** in favour of MCP
  servers. A new "Copilot extension" is therefore not the path: an **MCP server** is.
- **Copilot coding agent from Azure Boards** works only with GitHub repositories (Azure Repos is
  not supported). The GitHub Copilot app for Azure Repos (public preview) can work on pull
  requests and address review comments.
- Copilot code review is cloud-only; it is not available for Azure DevOps Server.

**Jira** — Atlassian's Rovo MCP server is generally available. It supports OAuth 2.1, or admin-
enabled API tokens for machine-to-machine use. The Jira REST API stays the deterministic path.

**Competitors.** CodeRabbit (cloud, GitHub/GitLab/Azure DevOps/Bitbucket) and Qodo (also
self-hosted, Azure DevOps Server) review pull requests generically, as does Copilot code review.
None of the sources found reviews **SAP Commerce business-flow impact** or **acceptance criteria
with evidence**; that, plus deterministic SAP analysis and validated fixes, is refactorX's
position.

**SAP Commerce.**
- The 2211 line moved to JDK 21 and Spring 6 (2211-jdk21.x).
- Composable Storefront (Angular) follows core's monthly update releases.
- Business processes are XML process definitions (nodes, actions, transitions) loaded at
  startup.
- Integrations use integration objects, OData and outbound sync.
- The model must therefore read SAP 2211 projects of both JDK lines and the storefront.

## 5. Target architecture

### 5.1 Overview

```mermaid
flowchart LR
  subgraph Sources["Source providers (replaceable)"]
    GH["GitHub App<br/>(exists, P06)"]
    ADO["Azure DevOps<br/>Services / Server (new)"]
  end
  subgraph Req["Requirement providers (new)"]
    AB["Azure Boards"]
    JR["Jira"]
    GI["GitHub Issues"]
  end
  Sources -->|webhook: PR created/updated| IN["Event intake<br/>verify → re-read PR via API → dedupe"]
  IN --> SNAP["PR snapshot<br/>head + merge base, changed files<br/>(content-addressed, P06)"]
  SNAP --> ENG["Deterministic engines<br/>PMD, ESLint, Opengrep, Trivy, CPD, nfr,<br/>SAP pack v2 (incremental)"]
  SNAP --> MODEL["SAP Commerce model v2<br/>types · beans · processes · OCC · integrations ·<br/>Solr · CMS · cron jobs · storefront"]
  MODEL --> CHG["Change model<br/>what each changed file is in SAP terms"]
  CHG --> IMP["Impact & risk engine<br/>graph traversal → business anchors →<br/>flows, integrations, user flows"]
  FLOW["Business-flow catalog<br/>(rules as code, versioned)"] --> IMP
  Req --> RQ["Requirements<br/>stories + acceptance criteria"]
  ENG --> AG
  IMP --> AG
  RQ --> AG
  AG["Review agents (bounded, cited, labelled)<br/>summary · impact explainer · standards ·<br/>requirements verifier · test advisor"] --> GATE["Grounding checks + policy gate<br/>(citations verified, noise budget, severity threshold)"]
  GATE --> PUB["Publication<br/>GitHub check + comments ·<br/>Azure DevOps status + threads"]
  GATE --> PORTAL["Portal: PR review page,<br/>fix workspace on PR head"]
  GATE --> MCP["refactorX MCP server (read-only)<br/>→ Copilot agent mode, coding agent,<br/>code review; other AI assistants"]
  GATE --> INSTR["Instruction files PR (opt-in)<br/>copilot-instructions.md, instructions/*, REVIEW.md"]
```

Everything left of "Review agents" is deterministic and runs without AI. The agents only
explain, summarise and compare, and every claim they make is checked against the snapshot
(existing ADR 0022 pattern). AI runs only where the project's AI policy allows it, with the
project's own model and key (ADR 0026).

### 5.2 Components

**A. Source provider interface (generalise P06).** One contract, two implementations (GitHub
exists, Azure DevOps new; GitLab and Bitbucket later):
- verify an event;
- read a pull request (head, base, merge base, iterations or pushes);
- download content at a commit;
- list changed files;
- post a status or check;
- create, update or resolve a comment thread;
- list linked work items;
- revoke.

Azure DevOps specifics:
- **Connection.**
  - Services: an Entra service principal (or a managed identity when refactorX runs in Azure),
    added to the Azure DevOps organisation with the least access needed.
  - Fallback: an organisation-scoped PAT stored with `SecretBox` (ADR 0026).
  - Server: a PAT, plus deployment inside the customer's network (Server is usually not
    reachable from the internet).
- **Events.** Service hook subscriptions for PR created and updated, and code pushed for branch
  reviews, with a per-connection secret over HTTPS. The payload is only a hint: the PR is
  re-read through the API. Duplicate and out-of-order events are handled by keying reviews on
  (repository, PR, head commit), as in P06.
- **Content.** The repository archive at the exact commit through the Items API (zip, version
  descriptor = commit), reusing unchanged files from earlier snapshots. Git is never run on
  repository configuration (same rule as ADR 0015).
- **Publication.**
  - One status (genre `refactorx`, name `review`) per PR iteration; the customer's branch policy
    decides whether it is required.
  - One summary thread, edited in place.
  - Inline threads anchored to file and line in the right iteration, with a per-PR budget and
    resolved automatically when the finding is gone.
- **Throttling.** Honour Retry-After; queue per organisation.

**B. SAP Commerce model v2 (extends the P04 pack).** New mappings, each with file:line evidence,
fixtures and an "available / partial / unavailable" capability state:

| Artefact | Read from | Becomes |
|---|---|---|
| Business processes | `*-process.xml` / process definitions (nodes, actions, transitions, waits, events), `*-spring.xml` action beans | process → action bean → Java class; process start points (e.g. order placement) |
| Integrations | Integration objects and items (ImpEx `IntegrationObject`, `IntegrationObjectItem`, attributes), outbound sync configuration, CPI/OData endpoints, `ConsumedDestination`/`Destination` data | integration → item types and attributes it exposes |
| OCC APIs | `@Controller`/`@RequestMapping` in `*webservices`/`occ` extensions, WsDTO definitions in `*-beans.xml`, field mappings (data mapper / `fieldSetLevelMapping`) | endpoint → facade → service; endpoint → DTO fields |
| Search | Solr indexed types/properties, value providers, facets (ImpEx) | indexed type/property → value provider bean → item attributes |
| CMS | component types (items.xml), page templates, restrictions, controllers | component → controller → facade |
| Jobs | cron jobs, triggers (ImpEx), `ServicelayerJob` | job → bean → schedule |
| Events | `AbstractEvent` subclasses, listeners (Spring) | event → listeners |
| Promotions and rules | rule definitions, conditions/actions beans, Drools modules | rule → action beans (pricing risk) |
| Configuration | `project.properties`, `local.properties` templates, `manifest.json` (aspects, extensions, properties), `localextensions.xml` | property key → beans/classes that read it; aspect → extensions |
| Composable Storefront | Angular modules, routing config, OCC endpoint configuration (`occ.endpoints`), CMS component mappings | route/user flow → OCC endpoint → backend |
| Type system changes | items.xml before/after | attribute added/removed/retyped, relation changes, deployment table changes → data-migration risk |

The model is built for the head and the merge base. Their **difference** is the change model:
"attribute `Order.deliveryInstructions` removed", "bean `commerceCheckoutService` alias now
points to `customCheckoutService`", "transition `checkFraud → sendOrderToERP` added in
`order-process`", "`OrderWsDTO.deliveryCost` removed".

**C. Business-flow catalog (new, rules as code).** Versioned per project like architecture rules
(ADR 0019); optionally kept in the repository as `.refactorx/flows.yml`. A flow is a name, an
owner, a criticality and **anchors**:
- process definitions, bean ids, item types and attributes;
- OCC endpoints, storefront routes;
- integration objects, cron jobs, Solr indexed types, CMS components;
- path globs.

Bootstrap:
- standard SAP Commerce flows are suggested from what the model finds: browse and search, cart,
  checkout, payment, order placement and fulfilment, returns, customer account, promotions, B2B
  approvals, and integrations such as order export to ERP or product import;
- each suggestion is marked *suggested* until the team confirms it. AI may propose flows
  (labelled), never silently.

**D. Impact and risk engine (new, deterministic).**
1. **Changed artefacts.** Take them from the change model.
2. **Traverse the dependency map plus SAP relations**, bounded:
   - injection, alias and override;
   - process action, event listener, interceptor;
   - DTO field, endpoint, storefront route;
   - integration object item, Solr property.
3. **Find the business anchors reached and the flows that own them.**
4. **Score risk per flow.** The score combines:
   - the **kind of change**, using weights reviewed by an SAP expert. Removed or retyped item
     attributes, bean alias overrides of platform services, process-definition edits,
     interceptors on core types, API contract changes and pricing or promotion rules weigh
     most; ImpEx data, Solr, CMS and cron jobs weigh less;
   - **blast radius** (how many anchors);
   - **test evidence** (tests that use the changed code, from ADD-A5);
   - **new findings** in the changed code;
   - later, **change history** (P10 slice 4 hotspots).
5. **Output.** Per flow:
   - the evidence chain;
   - risk (high, medium, low);
   - confidence:
     - *direct*: a typed relation;
     - *inferred*: same package or naming;
     - *not visible*: reflection, dynamic bean lookup, configuration outside the repository.

   The engine never says "safe": it says "no impact found in the model", with what the model
   does not cover.

**E. Requirement providers and acceptance-criteria verification (new).**
- **Sources.**
  - Azure Boards work items linked to the PR (API).
  - Jira issue keys found in the branch name, PR title or commit messages (Jira REST; Rovo MCP
    as an alternative).
  - GitHub issues referenced by the PR.
- **Snapshot.** Each run stores a hash of the requirement text, so a verdict is tied to the text
  it judged.
- **Parsing criteria.** Gherkin (Given/When/Then), numbered or bulleted lists, or the Azure
  Boards Acceptance Criteria field. Unparsable text is shown as one criterion with a warning.
- **Verifier agent.**
  - For each criterion it searches the change and the model (tools: diff, files, SAP model,
    impact result).
  - It returns a verdict from a fixed set, with cited lines, and says what would confirm it (a
    test, a manual check).
  - "Contradicted" needs quoted code.
  - Criteria about behaviour that source code cannot show (UI look, performance numbers,
    business data) get "cannot be checked statically", never a guess.
- **Traceability.** Changed files that no story explains are listed as "not traceable to a linked
  story" (scope drift); stories with no matching change are flagged.

**F. Review agents (new, on the existing orchestrator).** All are bounded, labelled and
citation-checked; when AI is off, deterministic sections still post.

| Agent | Inputs | Output |
|---|---|---|
| Change summariser | change model, diff, PR description, linked stories | plain summary by artefact kind, "why" from stories |
| Impact explainer | impact engine result | per affected flow: what could break and how to check it; never adds flows the engine did not find |
| Standards reviewer | engine findings, SAP rules, standards profile, changed hunks | top findings (noise budget), improvement suggestions as labelled AI, fix candidates where a recipe exists |
| Requirements verifier | criteria, change, model | verdict per criterion with evidence |
| Test advisor | tests that use the changed code, criteria | tests to run, missing tests per criterion (no generated tests until P09 can run them) |

**G. Standards profile (new, per project).**
- The engines' rules plus an SAP Commerce standards catalog extending the P04 Opengrep rules.
  Examples:
  - parameterised FlexibleSearch;
  - no `modelService.save` in loops;
  - converters and populators instead of hand mapping;
  - no hard-coded catalog versions;
  - session and catalog context handling in jobs;
  - interceptor side effects;
  - logging and configuration access;
  - deprecated APIs per 2211 update.
- Each rule has positive and negative fixtures. Severity, threshold and expiring exceptions are
  set per project (existing exception model).

**H. Publication and gate.**
- **Comment.** One summary comment or thread with:
  - the verdict;
  - impact by flow;
  - the acceptance-criteria matrix;
  - top standards findings;
  - what needs a person (ADD-A5);
  - links to the portal.
- **Inline comments.** Only for high-value findings, within a per-PR budget.
- **Status or check.** A conclusion from project policy, for example:
  - fail on new high or critical findings;
  - fail on high-risk impact to a critical flow without a linked story or a test;
  - fail on a contradicted acceptance criterion.
- **Incomplete reviews are never "success".**

**I. Copilot integration (new).**
1. **refactorX MCP server (read-only first).**
   - **Tools:**
     - `get_pr_review`;
     - `get_impact` (flows and evidence);
     - `get_acceptance_matrix`;
     - `get_business_flows`;
     - `search_findings`;
     - `get_checkpoints`;
     - `explain_finding`.
   - **Auth:** per-user tokens or OAuth, scoped to the user's projects.
   - **Clients:** Copilot agent mode in VS Code and Visual Studio, the Copilot coding agent and
     Copilot CLI, Copilot code review where MCP is configured, and other assistants (Claude
     Code, Cursor). This replaces the retired "Copilot Extension" route.
2. **Instruction files generated from the standards profile and the flow catalog (opt-in PR).**
   - Files: `.github/copilot-instructions.md`, `.github/instructions/sap-*.instructions.md` with
     `applyTo` (items.xml, `*-spring.xml`, ImpEx, OCC, storefront) and `REVIEW.md`.
   - On Azure Repos: the same text as organization, project, repository or path custom
     instructions.
   - Effect: Copilot code review applies the same SAP standards and knows the critical flows.
   - The files are treated as data: refactorX never reads instructions back from a customer
     repository (AGENTS.md rule).
3. **Hand-off of fixes.**
   - GitHub: "Fix with Copilot" opens an issue with the finding's evidence, which can be
     assigned to the Copilot coding agent; its PR is reviewed by refactorX like any other.
   - Azure Repos: refactorX's PR threads are the input for the GitHub Copilot app (preview).
   - Always optional; refactorX's own validated fixes (recipes, AI candidates in a workspace)
     stay available.
4. **Coexistence.**
   - When Copilot code review also runs, refactorX does not repeat line comments that Copilot
     already made on the same line (best effort, read from the thread list).
   - refactorX's status stays the gate, because it is deterministic and policy-bound.

**J. Enterprise.**
- SSO with Microsoft Entra ID (natural for Azure DevOps customers) and other OIDC providers.
- Tenant isolation, audit export, retention.
- AI data policy per project (no code to a model without the admin's switch and the project's own
  model; ADR 0026).
- Deployment options: the SaaS service, or inside the customer's network, which is required for
  Azure DevOps Server and preferred for SAP customers with strict data rules.
- These are P07 items, scheduled with this phase.

### 5.3 Data model additions (outline)

| Table | Purpose |
|---|---|
| `source_connections` (generalises `git_connections`) | provider (github, azure_devops), organisation/collection URL, project, auth kind, encrypted secret, status, revocation |
| `repository_links` | repository ↔ refactorX project, default branch, PR policy (publish, inline budget, gate rules) |
| `pr_reviews` (generalises `code_reviews`) | provider PR id, iteration, head/base/merge-base commits, state, requirement hash, verdict |
| `requirement_snapshots` | provider item id, type, title, acceptance-criteria text, parsed criteria, content hash |
| `acceptance_results` | review, criterion, verdict, evidence anchors, model, labelled AI |
| `sap_model_builds` | per snapshot: SAP model version, artefact counts, capability states |
| `business_flow_versions` | versioned catalog document (like `architecture_rule_versions`), author, suggested/confirmed anchors |
| `impact_results` | review, flow, risk, confidence, evidence chain |
| `publications` | provider thread/comment/status ids per review, for in-place updates and clean-up |
| `mcp_tokens` | per-user hashed tokens, scopes, expiry, last use |

All are workspace-scoped with composite foreign keys, as today; migrations with downgrade paths.

## 6. Roadmap

Each slice is shippable and gated like earlier phases:
- `make check`, `make test`, `make test-e2e`;
- a validation report and the docs;
- a fake provider for automated tests, plus a live check on the owner's pilot repository.

Sizes are relative (S, M, L, XL); calendar time depends on the team and is set after S0.

| Slice | Delivers | Size | Depends on | Owner inputs |
|---|---|---|---|---|
| **S0 Decisions and evaluation set** | ADRs: provider interface, Azure DevOps auth model, flow-catalog format, PR AI data policy, Copilot strategy. **Labelled PR set** from the pilot (20–50 merged PRs, including ones that caused incidents or rework, with their stories) to measure everything after | M | — | Pilot repository and access; which tracker (Azure Boards / Jira); SAP expert for weights |
| **S1 Azure DevOps connector** | Connection (Entra service principal; scoped-PAT fallback), service hooks, PR iterations and changes, content at commit, incremental review (P06 engine reuse), status + summary thread, revocation, fake Azure DevOps for tests | L | S0 | Azure DevOps organisation/project for the live check; Entra app registration |
| **S2 SAP Commerce model v2** | Processes, integrations, OCC + DTOs, Solr, CMS, jobs, events, promotions, configuration, storefront; change model between head and base; capability states; fixtures per artefact | XL | S0 | SAP expert review of mappings; a representative (anonymised or open-source) 2211 project |
| **S3 Business flows and impact** | Flow catalog (bootstrap, editor, versions, YAML), impact & risk engine, "Impact" section in PR and portal, evaluation on the labelled set (recall of affected flows, precision of high-risk flags) | L | S2 | Team confirms the pilot's flows |
| **S4 Requirements and acceptance criteria** | Azure Boards, Jira, GitHub Issues providers; criteria parser; verifier agent; traceability and scope-drift; matrix in PR and portal; agreement with human reviewers measured | L | S1, S3 (for evidence), AI policy | Tracker access; AI model and key for the pilot project |
| **S5 Review agents, standards and gate** | Change summariser, impact explainer, standards reviewer with SAP standards catalog v1, test advisor, noise budget, inline comments, policy gate, "Fix this" → workspace on PR head | L | S1, S3 | Agreement on gate rules with the pilot team |
| **S6 Copilot integration** | MCP server (read-only tools, tokens), instruction-file generator PR and Azure Repos custom-instruction text, coexistence with Copilot code review, "Fix with Copilot" hand-off on GitHub | M | S3–S5 | Copilot licences in the pilot org; decision on MCP hosting and access |
| **S7 Enterprise for this product line** | Entra SSO, tenancy hardening, audit export, retention, AI cost controls per org, Azure DevOps Server support with in-network deployment, scale on large SAP repos (≥ 15,000 files) with measured times | XL | S1–S5; P07 decisions | Identity provider, hosting tier, operators, on-prem pilot if Server is in scope |
| **S8 Pilot and general availability** | Run on the pilot's real PRs for an agreed period; measured precision, recall, agreement, noise and time; fix what the pilot finds; admin and user guides; pricing inputs | L | S1–S7 | Pilot team feedback; go/no-go |
| **(parallel) P09 Tiers 1–2** | Compile and unit tests of SAP Commerce in an isolated sandbox with the customer's licensed distribution, so reviews can say "builds and tests pass" | XL | P09 | Paid compute; customer's SAP distribution and licence terms |

**First usable release (MVP): S0 + S1 + S2 (processes, OCC, integrations, types) + S3 + S5 on
Azure DevOps Services and GitHub.** S4 (acceptance criteria) follows immediately. It depends on
the tracker and an AI key, but its UI and contract can be built alongside S5. S6 makes the
results available inside Copilot.

### Acceptance targets

Targets are set in S0 from the pilot baseline, not invented here. They are measured on the
labelled PR set and reported with their sample size:

| Measure | Definition |
|---|---|
| Impact recall | Share of known affected flows (from incidents and rework) that the review flagged |
| High-risk precision | Share of "high risk" flags the pilot's reviewers agree with |
| Criterion agreement | Agreement between the verifier's verdict and a human reviewer per criterion |
| Noise | Inline comments per PR, and the share the team resolves as "not useful" |
| Latency | Time from PR update to status posted, at the pilot's repository size |
| Coverage honesty | Share of reviews that state at least one "not visible" area, which must not be zero for a real SAP project |

## 7. Risks and how the design handles them

| Risk | Handling |
|---|---|
| AI invents impact or claims a criterion is met | Deterministic impact first; agents only explain results the engine found; citations verified against the snapshot; verdicts need quoted code; labelled AI; incomplete reviews never pass |
| SAP projects are heavily customised; standard flow anchors do not match | Bootstrap marks anchors *suggested*; the team confirms; capability states and "not visible" are reported per review |
| Reflection, dynamic bean lookup, configuration outside the repository | Confidence levels and explicit "not visible"; never "safe" |
| Builds and tests cannot run without the customer's SAP distribution | Every review says "source-level"; P09 Tiers 1–2 with the customer's licensed distribution in their environment or an isolated sandbox |
| Azure DevOps auth changes (OAuth retirement, global PATs retiring 1 Dec 2026 or later) | Entra service principal or managed identity from day one; organisation-scoped PATs only as fallback; PATs for Server |
| Unsigned Azure DevOps webhooks | Treat as hints; re-read through the API; per-connection secret; rate-limit and dedupe |
| Azure DevOps Server not reachable from the internet | In-network deployment (S7) |
| Overlap with Copilot code review | Complement: feed Copilot via instructions and MCP; refactorX is the deterministic, SAP-aware gate and system of record |
| Customer code sent to an AI provider | Per-project AI switch, the project's own model and key, masking, audit (ADR 0012, 0026); deterministic sections work without AI |
| Noise kills adoption | Noise budget, severity thresholds, dedupe with Copilot, resolved threads when fixed, measured in S8 |
| Licensing | No SAP SDK redistribution; every new engine or library licence checked before adoption (ENGINE_ADOPTION.md) |

## 8. Owner decisions (answered 26 November 2026)

| # | Decision | Answer | How it is applied |
|---|---|---|---|
| 1 | Pilot repository and permission to use its PRs, incidents and stories | Provided later | S0's evaluation set and every live check wait for it; S1–S3 are built and tested with fakes and synthetic SAP fixtures meanwhile ([P13 evaluation protocol](validation/P13_EVALUATION_PROTOCOL.md)) |
| 2 | Platforms in the first release | Azure DevOps Services **and** Server, and GitHub | One provider interface; Services via Microsoft Entra service principal, Server via PAT inside the customer's network; GitHub App as today (ADR 0028) |
| 3 | Trackers | Azure Boards **and** Jira | Both in S4; acceptance criteria are read from the Azure Boards field when present and from the story description otherwise (Jira has no standard field); where the pilot writes them is confirmed with the pilot data |
| 4 | AI model and permission | Claude; code excerpts may be sent for the pilot project | The pilot project's AI switch and its own Claude key (ADR 0026); deterministic sections work without AI |
| 5 | Merge gate during the pilot | **Report only** | refactorX posts an optional status and comments; it never blocks a merge in the pilot (the branch policy stays optional); the conclusion shows what would have failed |
| 6 | Copilot | GitHub Copilot licences available | S6 builds the MCP server and the instruction files for the pilot organisation |
| 7 | Hosting | Both: refactorX's service and deployment inside the customer's network | SaaS for GitHub and Azure DevOps Services; in-network deployment for Azure DevOps Server (S7) |
| 8 | SAP expert | Agreed | Reviews the risk weights (S3) and the SAP standards catalog (S5) before they are called validated |

## 9. Sources

- Azure DevOps service hooks and PR events: [Service hooks in Azure DevOps](https://learn.microsoft.com/en-gb/azure/devops/integrate/concepts/service-hooks?view=azure-devops), [Web hooks](https://learn.microsoft.com/en-us/azure/devops/service-hooks/services/webhooks), [Hookdeck guide (header visibility)](https://hookdeck.com/webhooks/platforms/guide-to-azure-devops-webhooks-features-and-best-practices)
- PR status and branch policies: [Configure a branch policy for an external service](https://learn.microsoft.com/en-us/azure/devops/repos/git/pr-status-policy), [Pull request statuses REST API](https://learn.microsoft.com/en-us/rest/api/azure/devops/git/pull-request-statuses), [Create a PR status server](https://learn.microsoft.com/el-gr/azure/devops/repos/git/create-pr-status-server?view=azure-devops)
- Work items and acceptance criteria: [Pull request work items API](https://learn.microsoft.com/en-us/rest/api/azure/devops/git/pull-request-work-items), [Work items list API](https://learn.microsoft.com/en-us/rest/api/azure/devops/wit/work-items/list), [Work item fields](https://learn.microsoft.com/azure/devops/boards/work-items/guidance/work-item-field)
- Azure DevOps authentication: [Authenticate with Microsoft Entra ID](https://learn.microsoft.com/en-us/azure/devops/integrate/get-started/authentication/entra?view=azure-devops), [Azure DevOps OAuth (deprecated)](https://learn.microsoft.com/en-us/azure/devops/integrate/get-started/authentication/oauth?view=azure-devops), [Retirement of global PATs](https://devblogs.microsoft.com/devops/retirement-of-global-personal-access-tokens-in-azure-devops), [Mend notice (global PAT and OAuth)](https://docs.mend.io/integrations/latest/azure-devops-global-pat-and-oauth-1.0-deprecation)
- Azure DevOps MCP: [Remote MCP server GA](https://devblogs.microsoft.com/devops/azure-devops-remote-mcp-server-ga/), [MCP server overview](https://learn.microsoft.com/en-us/azure/devops/mcp-server/mcp-server-overview), [Remote MCP server](https://learn.microsoft.com/en-us/azure/devops/mcp-server/remote-mcp-server)
- Copilot code review: [Copilot code reviews for Azure Repos (docs)](https://learn.microsoft.com/en-us/azure/devops/repos/git/copilot-code-reviews), [GA announcement](https://devblogs.microsoft.com/devops/copilot-code-reviews-for-azure-repos-is-generally-available/), [GitHub changelog 17 Nov 2026](https://github.blog/changelog/2026-11-17-copilot-code-review-adaptive-effort-secret-detection-and-more), [Using Copilot code review](https://docs.github.com/copilot/using-github-copilot/code-review/using-copilot-code-review), [Code review concepts (skills, MCP)](https://docs.github.com/en/copilot/concepts/agent-capabilities/agent-powered-workflows-and-operations/code-review), [Repository custom instructions](https://docs.github.com/copilot/customizing-copilot/adding-custom-instructions-for-github-copilot), [Restato: instruction branch change](https://blog.restatolabs.com/github-copilot-code-review-customization-guide/)
- Copilot Extensions and agents: [Sunset of GitHub App-based Copilot Extensions](https://github.blog/changelog/2025-09-24-deprecate-github-copilot-extensions-github-apps/), [Use GitHub Copilot with Azure Boards](https://learn.microsoft.com/en-us/azure/devops/boards/github/work-item-integration-github-copilot?view=azure-devops), [Azure DevOps and the GitHub Copilot app (preview)](https://devblogs.microsoft.com/devops/azure-devops-integration-with-the-github-copilot-app-public-preview/)
- Jira: [Atlassian Rovo MCP server](https://github.com/atlassian/atlassian-mcp-server), [Rovo MCP authentication](https://developer.atlassian.com/cloud/rovo-mcp/guides/authentication-and-authorization/)
- Competitors: [Best AI code review tools for Azure DevOps 2026 (HackerNoon)](https://hackernoon.com/best-ai-code-review-tools-for-azure-devops-2026), [Kodus comparison](https://kodus.io/en/azure-devops-ai-code-review-tools/), [Qodo guide (vendor)](https://www.qodo.ai/academy/best-ai-code-review-tools-for-azure-devops/)
- SAP Commerce: [2211 JDK 21 framework update (SAP KBA 3662098)](https://userapps.support.sap.com/sap/support/knowledge/en/3662098), [Release Ready Kit](https://www.sap.com/netherlands/documents/2022/11/ec08a34d-507e-0010-bca6-c68f7e60039b.html), [Business process engine architecture (SAP Learning)](https://learning.sap.com/courses/expanding-upon-technical-essentials-of-sap-commerce-cloud-es/identifying-the-business-process-engine-architecture_b7a7f13b-4c23-4392-bfa8-6c215a263ee8), [Integration objects and outbound sync (DEV)](https://dev.to/mikolayek/commerce-cloud-exporting-integration-object-using-delta-detection-57kk)
