# P13 validation report — SAP Commerce pull request review connector

Plan: [PR_REVIEW_CONNECTOR.md](../PR_REVIEW_CONNECTOR.md). Phase status: IN_PROGRESS.

## S0 — decisions and evaluation set (26 November 2026)

- The owner's decisions are recorded in the plan (§8).
- [ADR 0028](../adr/0028_SOURCE_PROVIDERS_AND_AZURE_DEVOPS.md) covers the provider interface and
  the Azure DevOps connector.
- The [evaluation protocol](P13_EVALUATION_PROTOCOL.md) defines what the pilot provides, the
  labelling format, the measures and data protection.
- **Waiting:** the labelled pull-request set needs the pilot repository (owner decision 1). No
  accuracy figure exists yet, and none is claimed.

## S1 — Azure DevOps connector (26 November 2026)

What was built:

- **Provider interface** (`crp_analysis/sources/provider.py`).
  - The review pipeline (`crp_worker/git_review.py`) talks only to `RepositoryClient`.
  - GitHub sits behind it through `GitHubRepository`, delegating to the unchanged P06 client.
  - Provider-neutral errors (unavailable, access, not found, conflict).
- **Azure DevOps client** (`sources/azure_devops.py`):
  - Sign-in with an organisation-scoped token, or a Microsoft Entra app (client credentials,
    token cached in memory).
  - REST 7.1 on Services, 7.0 on Server 2022; older Servers are refused in plain language.
  - Organisation URLs are limited to Services and the operator's listed Server hosts (no
    arbitrary internal addresses).
  - Reads pull requests, iterations, merge bases, trees, blobs (checked against their Git ids)
    and the Items ZIP at the exact commit, without Git.
  - Throttling honours Retry-After (at most 30 s per wait, bounded retries). A token rejected
    with 203/401/403 is an access error, never retried.
  - Statuses on the reviewed iteration, or on the commit for branch reviews.
  - One closed summary thread, edited in place.
  - Service-hook subscriptions created and deleted.
- **Pipeline changes.** The archive layout (root or one wrapping folder) is decided against the
  commit's tree. Snapshots and intakes record the provider.
- **API** (`routes/azure_devops.py`):
  - Connect: tested before saving; the credential and hook secret are encrypted with `SecretBox`
    and bound to workspace and URL.
  - Replace sign-in (clears "needs attention"), refresh, remove (deletes hooks), manual-hook
    secret (admins only).
  - Service-hook intake: basic-auth secret checked in constant time; one answer for unknown
    connections and wrong secrets; deliveries recorded once; events are hints and the pull
    request is re-read.
  - Projects connect Azure DevOps repositories like GitHub ones; hooks are created on connect,
    with **Try again**.
- **Data:** migration 0017 (upgrade, model check and downgrade round trip pass).
- **UI:**
  - **Administration → Repositories** (renamed from GitHub) with **Connect Azure DevOps** and
    organisation cards.
  - Provider-aware project settings, hook status and manual steps, review list and review page.
- **Fake Azure DevOps** (`crp_devtools/testing/fake_azure_devops.py`), labelled. Covers tokens,
  the Entra token endpoint, 203 sign-in page, API-version range, Items ZIP (root or wrapped),
  iterations, statuses, threads, subscriptions, deliveries and failure injection.
- **Docs:** [AZURE_DEVOPS.md](../AZURE_DEVOPS.md) (setup, permissions with Microsoft sources,
  troubleshooting, live-check list), ADR 0028 implementation notes, UI_SPEC, GITHUB.md (renamed
  menu).

Evidence (macOS arm64, Python 3.14, PostgreSQL and Temporal dev server started by the tests):

| Check | Result |
|---|---|
| `packages/analysis/tests/test_azure_devops_sources.py` | 13 passed: URL rules, credential hints, hook auth and event parsing, reading a PR and exact commits, wrapped archive detection, Server 7.0 and too-old Server, Entra sign-in once, revoked token, throttling, publication (iteration status, closed thread edited in place, recreated when deleted, commit status), missing publish permission, subscriptions, outage |
| `services/api/tests/test_azure_devops_api.py` | 5 passed: no secret key → refused; bad URL and token refused with nothing stored; secrets never returned and stored encrypted; Entra app; hooks created on connect; forged and unknown-connection events refused alike; duplicates; "updated" for a reviewed commit ignored; pushes; closing cancels; disconnect deletes hooks; manual steps and retry; needs-attention until a tested replacement; removal |
| `services/worker/tests/test_p13_azure_devops.py` | 2 passed on the real stack (API, worker, Temporal, PostgreSQL, analyzers): first review exact to the commit; PR reviewed against its merge base; status on iteration 1 then 2; one thread edited in place; wrapped archive; revoked token → FAILED, needs attention, refused until replaced, then reviews resume |
| P06 GitHub suites unchanged | `test_p06_github.py` 11 passed; `test_github_sources.py` 19 passed; `test_github_api.py` 3 passed |
| `apps/web/e2e/p13-azure-devops.spec.ts` | passed (31 s): wrong token refused in plain language, connect, token never shown, project connect with hooks, posting allowed, PR via service hook, "Posted to Azure DevOps", review page, fake's status and thread checked; screenshots light, dark and 390 px with no horizontal scroll |
| `make check` | exit 0 |
| `make test` | exit 0: 673 pytest passed (14 min; 653 before S1) + 30 vitest |
| `make test-e2e` | exit 0: 28/28 passed (5.8 min; 27 before S1), run with the Mac kept awake |

Remaining for S1 (BLOCKED on the pilot): the live check in [AZURE_DEVOPS.md §8](../AZURE_DEVOPS.md)
against the pilot's Azure DevOps organisation (and Server 2022 if in scope). Managed identity
sign-in is planned with in-network deployments (S7). Fix pull requests on Azure DevOps are not
offered yet.

## S2a — SAP Commerce model v2 and the change model (26 November 2026)

What was built ([ADR 0029](../adr/0029_SAP_COMMERCE_MODEL_AND_CHANGE_MODEL.md)):

- **SAP model** (`crp_analysis/frameworks/sap_model.py`). It reads:
  - business processes: steps, action beans, transitions, waits, starts from Spring properties
    and `createProcess`/`startProcess`;
  - item types, attributes (type, persistence, modifiers), relations and enum values;
  - beans and aliases;
  - ImpEx: jobs, cron jobs, triggers, integration objects, items and attributes, outbound
    channels and sync streams, and Solr indexed types and properties;
  - OCC and storefront request mappings (multi-line annotations), handlers, returned DTOs, and
    `*-beans.xml` fields;
  - events, listeners and publishers;
  - configuration keys and their reads.

  Every fact has file:line evidence. Configuration values are never stored: a short hash, or
  presence only for secret-like keys and URLs with credentials.
- **Graph:** the model's links join the dependency graph (21 relation kinds, resolved or
  declared), ready for the S3 impact traversal. The pack is now `crp-pack-sap-commerce-v2`, with
  a capability state per area.
- **Change model:**
  - head vs merge base: added, removed and changed facts, removals first;
  - stored on reviews (`changes.sap`, `result.sap_changes`);
  - listed in the summary comment on GitHub and Azure DevOps, and in a new review-page card.
- **Fixed on the way:** long paths in a review's "What changed" card widened the page on phones.
- **Fixture:** `fixtures/projects/sap-commerce-flows` (synthetic, labelled).

Evidence:

| Check | Result |
|---|---|
| `packages/analysis/tests/test_sap_model.py` | 8 passed: every area read with line evidence (incl. a two-line request mapping); configuration values never stored or copied into evidence; 21 graph relations with evidence and classifications; capability states; an upload without processes says so; the change model names 9 changes in plain language with removals first and ignores the password's new value; ImpEx quoting and REMOVE; storefront endpoints and non-configuration reads; escaped summary-comment lines |
| `services/worker/tests/test_p13_azure_devops.py::test_a_pull_request_reports_its_sap_commerce_changes` | passed on the real stack: an Azure DevOps pull request that removes `Order.deliveryInstructions` and reroutes `order-process` reports exactly those two changes, with the line, in the review and in the summary thread |
| `apps/web/e2e/p13-azure-devops.spec.ts` | passed: the review page shows "1 SAP Commerce change" with its badge, label and location, and the summary thread says so; light, dark and 390 px with no horizontal scroll |
| P04 framework tests | `test_frameworks.py` 13 passed unchanged |
| `make check` | exit 0 |
| `make test` | exit 0: 685 pytest passed (12 min) + 30 vitest |
| `make test-e2e` | exit 0: 28/28 passed (4.5 min), Mac kept awake |

Remaining for S2 (S2b):
- CMS components, page templates and controllers;
- promotion and rule-engine definitions;
- composable storefront routes and OCC endpoint configuration;
- `manifest.json` aspects;
- ImpEx data rows beyond jobs, integrations and Solr.

The SAP expert's review of mappings and change weights is still open (owner decision 8). No
accuracy is claimed until the pilot's labelled set exists.
