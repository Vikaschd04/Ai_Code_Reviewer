# ADR 0028 — Source providers and the Azure DevOps connector

Status: accepted; implemented in P13 slice S1 (26 November 2026), verified against the labelled fake Azure DevOps; the live check waits for the pilot organisation. Date: 26 November 2026. Owner: repository
owner (P13 decisions of 26 November 2026: Azure DevOps Services and Server, and GitHub, in the
first release; report-only status during the pilot; hosting both as a service and inside the
customer's network). Plan: [PR_REVIEW_CONNECTOR.md](../PR_REVIEW_CONNECTOR.md).

Context and constraints:

- P06 built pull request and branch reviews for GitHub (ADR 0015): exact head commits, merge-base
  comparison, per-file reuse, publication behind an admin switch. Its tables already carry a
  `provider` column on installations and webhook deliveries, but the code is GitHub-specific.
- The pilot uses Azure DevOps — Services (cloud) and Server (on premises) — and GitHub.
- Azure DevOps authentication is changing:
  - Azure DevOps OAuth takes no new registrations (since April 2025) and retires in 2026.
  - Global personal access tokens stop working on 1 December 2026 (one copy of the
    announcement says 27 January 2027).
  - Microsoft recommends Microsoft Entra ID: service principals, managed identities, Entra
    OAuth.
  - Azure DevOps Server keeps PATs.
- Azure DevOps service-hook webhooks are **not signed**. Header values are visible to anyone who
  can see the subscription.
- Repository content is untrusted: Git is never run on its configuration, and nothing in the
  repository is executed (ADR 0015).

Decision:

1. **A provider interface** (`crp_analysis/sources/provider.py`) that the review pipeline uses;
   GitHub (refactored from P06) and Azure DevOps implement it. Operations:
   - Read a pull request: id, title, description, author, draft, source and target branches,
     head commit, latest iteration (Azure DevOps) or push.
   - Find the merge base of two commits.
   - Download the repository at a commit, as a ZIP or as tree plus blobs.
   - List the changed paths of a pull request.
   - Post a status or check: pending, succeeded, failed, not applicable, error.
   - Create or update the summary comment or thread, found again by a hidden marker.
   - Create, update or resolve inline threads (S5).
   - List the work items linked to a pull request (S4).
   - Revoke.

   Provider differences stay inside the implementations; the pipeline, policies, publication text
   and audit are shared.
2. **Azure DevOps connections are configured in the portal by a workspace admin.**
   - Fields:
     - organisation URL (Services `https://dev.azure.com/{org}`, or a Server collection URL);
     - project or projects;
     - authentication kind and its secret.
   - Authentication:
     - **Services:** a Microsoft Entra service principal — tenant, client id, and a client secret
       or certificate. Its tokens are requested for the Azure DevOps resource and cached until
       shortly before expiry. A managed identity can be used instead when refactorX runs in
       Azure.
     - **Fallback for Services:** an organisation-scoped PAT.
     - **Server:** a PAT.
     - Every secret is stored encrypted with `SecretBox`, bound to the workspace and connection
       (as in ADR 0026), and never returned or logged.
   - Minimum access:
     - Code (read) to review.
     - Code (status) and pull request threads (contribute) to publish.
     - Service hooks (edit) to create subscriptions.
     - Work items (read) for S4.
   - **Testing a connection** reads the organisation's connection data and the selected project
     before it is saved, the same pattern as API keys in ADR 0026.
3. **Events are hints; the API is the truth.**
   - Service-hook subscriptions: `git.pullrequest.created` and `git.pullrequest.updated` for pull
     requests, `git.push` for branch reviews.
   - They are created through the Subscriptions API when the identity may (otherwise the portal
     shows the exact manual steps).
   - The web hook uses HTTPS and a per-subscription random secret, sent as basic
     authentication. The basic-auth field names are confirmed against the live API in S1.
   - refactorX:
     - accepts an event only when the secret matches;
     - records the delivery once, deduplicated per subscription and notification id;
     - then re-reads the pull request through the API.

     A forged or replayed event can at most make refactorX review the real current state of a
     pull request it may already read.
   - Reviews are keyed on (connection, repository, pull request, head commit), as in P06, so
     duplicate and out-of-order events converge.
4. **Content without running Git.**
   - The repository at the exact commit comes from the Items API as a ZIP (version descriptor =
     commit), with the P06 limits on size, file count and paths.
   - The merge base comes from the merge-bases API.
   - Unchanged files are reused from earlier snapshots of the same repository, by blob identity.
   - Whether the archive call takes the folder as `path` or `scopePath` is confirmed against the
     live API in S1. A per-file fallback is used when the archive is refused or too large.
5. **Publication.**
   - A pull request status with genre `refactorx` and name `review`, posted for the reviewed
     iteration with a link to the portal. During the pilot the status is informational: the
     customer's branch policy stays optional, and the text says what would have failed.
   - The summary is one thread with a hidden marker, edited in place.
   - Inline threads (S5) are anchored to file and line in the reviewed iteration, kept within a
     per-PR budget, and resolved when the finding is gone.
   - Incomplete reviews never report success.
   - Publication stays off until a project admin switches it on (P06 rule).
6. **Throttling and failures.**
   - Azure DevOps rate limiting is honoured: Retry-After, a queue per organisation, bounded
     retries.
   - A 401 or 403 marks the connection as needing attention, with a plain reason; nothing is
     retried with other credentials.
7. **API versions.**
   - Services: `api-version=7.1`.
   - Server: the newest version the collection reports (Azure DevOps Server 2022: 7.0),
     recorded per connection.
   - Unsupported Server versions are refused with a plain message.
8. **Deployment.**
   - Services and GitHub: refactorX's hosted service.
   - Server, usually unreachable from the internet: refactorX deployed inside the customer's
     network (P13 S7). The connector code is the same.

Alternatives considered:

- **Azure DevOps OAuth:** deprecated, and no new registrations. Rejected.
- **Global PATs:** retiring. Rejected.
- **An Azure DevOps Marketplace extension:**
  - It runs inside the Azure DevOps UI but still needs a backend, and it adds a publishing and
    review process.
  - It could later surface refactorX results as a pull request tab.
  - Deferred.
- **Cloning with Git:** runs repository configuration (hooks, filters, submodules) on our
  servers. Rejected, as in ADR 0015.
- **Trusting webhook payloads:**
  - They are unsigned, and their headers are visible to subscription viewers.
  - Rejected: every event is re-read through the API.

Consequences:

- P06's GitHub client moves behind the interface without behaviour change. Its existing tests
  must keep passing unchanged, so the refactor is behaviour-preserving.
- A fake Azure DevOps (`crp_devtools/testing/fake_azure_devops.py`), like the fake GitHub,
  drives worker, API and browser tests. The live check against the pilot organisation is
  recorded separately and stays BLOCKED until the pilot is available.
- Migrations generalise `git_installations` into provider connections (Azure DevOps fields: URL,
  auth kind, encrypted secret, API version) with downgrade paths.

Evidence (to be produced in S1): provider-interface tests for both providers;
fake-Azure-DevOps tests:
- events and their deduplication;
- forged secret refused;
- re-read of the pull request;
- archive and merge base;
- status and thread publication, updated in place;
- revocation and 401/403;
- Server API version.

Plus the P06 GitHub suite unchanged, and a browser journey connecting a fake Azure DevOps
organisation and seeing a PR review with its status.

Implementation notes (S1, 26 November 2026):

- **Code layout.**
  - Interface and neutral errors: `crp_analysis/sources/provider.py` (`RepositoryClient`,
    `SourceError` family, `Published`).
  - GitHub: `GitHubRepository` in `sources/github.py`, delegating to the unchanged P06 client.
  - Azure DevOps: `sources/azure_devops.py`.
  - The worker (`crp_worker/git_review.py`) uses only the interface.
- **Data model.** Migration 0017 reuses `git_installations` and `git_repositories`:
  - `git_installations` gains the URL, auth kind, encrypted credential, its hint, API version,
    encrypted hook secret and `attention`.
  - `git_repositories` gains repository and project GUIDs.
  - `git_connections.hooks` records the subscriptions or why they need manual set-up.
  - Sources and intakes accept the mode `azure_devops`.
- **Archive layout.** The Items ZIP's layout is decided against the commit's tree: it is
  "wrapped" only when every entry sits under one folder the tree does not have.
- **Summary thread.** Created with status *closed*, so it never blocks a "resolve all comments"
  policy; edited in place through its first comment.
- **Service hooks.**
  - Subscriptions use `resourceDetailsToSend: all`. Payloads are never stored; reducing this to
    *minimal* is a live-check item.
  - Deliveries are keyed `subscriptionId:notificationId`.
  - "Updated" events whose source commit was already reviewed queue nothing.
  - The hook address is `CRP_PUBLIC_API_URL`, else the first allowed web origin.
- **Access errors.** An access error during a review or refresh sets `attention`. Reviews and
  events then stop until an admin replaces the sign-in (tested first).
- **Status mapping.**
  - `succeeded`: complete, nothing at the threshold.
  - `failed`: threshold reached.
  - `error`: incomplete or failed.
- **Deferred.**
  - Managed identity (with in-network deployments, S7).
  - Fix pull requests on Azure DevOps.
  - Inline threads (S5).
- **Runbook.** [AZURE_DEVOPS.md](../AZURE_DEVOPS.md), including the live-check list.
