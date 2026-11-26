# Azure DevOps setup, permissions and runbook (P13 S1)

refactorX reviews pull requests and default-branch pushes in **Azure Repos**: Azure DevOps
Services (cloud) and Azure DevOps Server 2022 or later (on premises). Design:
[ADR 0028](adr/0028_SOURCE_PROVIDERS_AND_AZURE_DEVOPS.md). Plan: [PR_REVIEW_CONNECTOR.md](PR_REVIEW_CONNECTOR.md).

ZIP uploads, folder captures and GitHub keep working whether or not Azure DevOps is set up.

What refactorX does and does not do:

- It reads the exact commit of a pull request or branch through the REST API. It never runs Git
  and never executes repository content.
- It reviews the change against the merge base, as for GitHub, and shows the result in the
  portal.
- When a project admin allows it, it posts **one status** on the reviewed update and **one
  summary comment** (a closed thread, so it never blocks "all comments resolved"). The comment is
  edited in place on later pushes.
- It never approves, completes or abandons a pull request. Whether the status blocks merging is
  decided by **your branch policy**, not by refactorX. During the pilot keep that policy
  optional (report only).

## 1. Server settings (operator, once)

| Setting | Needed | What it does |
|---|---|---|
| `CRP_SECRETS_KEY` (or `CRP_SECRETS_KEY_FILE`) | yes | Encrypts stored sign-ins and service-hook secrets (AES-256-GCM, ADR 0026). Without it Azure DevOps cannot be connected. If it changes, admins enter the sign-ins again |
| `CRP_PUBLIC_API_URL` | when the API has its own public address | Where Azure DevOps sends events: `<address>/v1/azure-devops/hooks/<connection>`. Without it, the first allowed web origin is used (correct when the web host forwards `/v1` to the API) |
| `CRP_AZURE_DEVOPS_SERVER_HOSTS` | Azure DevOps Server only | Comma-separated host names of your Server, for example `devops.example.com`. Services (`dev.azure.com`, `*.visualstudio.com`) is always allowed. Any other address is refused, so admins cannot point refactorX at internal systems |
| `CRP_AZURE_DEVOPS_AUTHORITY_URL` | sovereign clouds only | Microsoft Entra sign-in host; default `https://login.microsoftonline.com` |

Azure DevOps Server is usually not reachable from the internet: run refactorX inside your network
(plan slice S7). The connector code is the same.

## 2. Choose how refactorX signs in (organisation admin)

**Microsoft Entra app (recommended for Services).** Not tied to a person; Microsoft's
recommended way for services
([service principals and managed identities](https://learn.microsoft.com/en-us/azure/devops/integrate/get-started/authentication/service-principal-managed-identity?view=azure-devops)).

1. In Microsoft Entra ID, register an application and create a client secret. Note the
   directory (tenant) ID and the application (client) ID.
2. In Azure DevOps: **Organization settings → Users → Add users**. Add the app's *service
   principal* (Enterprise applications pane object, not the app registration).
   - Adding it to an Entra group does not grant organisation access.
   - Only identities from the tenant the organisation is connected to can be added.
3. Give it access to the projects to review:
   - Readers to review.
   - Contributors to post statuses and comments.
   - "Edit subscriptions" on service hooks to let refactorX create them.

refactorX requests tokens for the Azure DevOps resource (`499b84ac-1321-427f-aa17-267ca6975798`)
and keeps them in memory until shortly before they expire (about an hour).

**Personal access token (Server; or a quick trial on Services).**

- Create it for one organisation, never "all accessible organisations". Global tokens are being
  retired.
- Give it the smallest set of scopes:

| Scope | Why |
|---|---|
| Code: Read | review (read pull requests, commits, trees, files, the commit archive) |
| Code: Status | post the status (only if a project allows posting) |
| Pull Request Threads: Read & write | the summary comment (only if a project allows posting) |

Creating service hooks needs permission to edit service-hook subscriptions in the project. If the
token or app cannot do that, refactorX shows the steps to create them by hand (section 4).

Scope sources:
- [Statuses (vso.code_status)](https://learn.microsoft.com/en-us/rest/api/azure/devops/git/statuses/list?view=azure-devops-rest-7.1);
- [Pull Request Threads (vso.threads_full)](https://learn.microsoft.com/en-us/rest/api/azure/devops/git/pull-request-threads/create?view=azure-devops-rest-7.1).

## 3. Connect (workspace admin, in refactorX)

1. Open **Repositories** in the sidebar (Administration) and fill in **Connect Azure DevOps**:
   - the organisation address (`https://dev.azure.com/your-organisation`, or a Server collection
     such as `https://devops.example.com/tfs/DefaultCollection`);
   - the sign-in.
2. Choose **Test and connect**. refactorX:
   - signs in;
   - chooses the REST version (7.1 on Services, 7.0 on Server 2022);
   - lists the repositories it can read;
   - stores the sign-in encrypted.

   Nothing is saved if the test fails. The sign-in is never shown again. The page shows only
   which kind it is ("Token ending …", "Entra app …").
3. In a project, open **Settings → Connect a repository**, choose the repository (grouped under
   *Azure DevOps*) and **Connect and review**.
   - The default branch is reviewed right away.
   - refactorX creates three service hooks for that repository: pull request created, pull
     request updated, and code pushed.
4. To post results, tick **Post a status and one summary comment on Azure DevOps** and save.
   *Mark the status failed for new problems that are at least …* stays "Never fail" in the
   pilot: the status then always reads as information.

## 4. Service hooks set up by hand

When refactorX could not create the hooks, the project's repository card says so and shows,
for admins:
- the address;
- the user name (`refactorx`);
- the three events;
- the password, on request.

In Azure DevOps (**Project settings → Service hooks → + → Web Hooks**), create one subscription
per event:
- filter it to the repository;
- send it to that address with basic authentication;
- keep "Resource details to send" at *All*.

Then choose **Try again** in refactorX, or leave the manual subscriptions in place. Azure DevOps' **Test** button sends sample data; refactorX answers it with 200 "ignored" (never an error, which would put the subscription on probation). A wrong user or password gets 401.

Azure DevOps does not sign events, and their settings are visible to anyone who can see the
subscription. refactorX therefore:
- accepts an event only with the connection's secret;
- records it once (subscription + notification id);
- treats it only as a hint: the pull request or branch is always read again through the API.

"Pull request updated" also fires for votes and reviewer changes. When the event's commit was
already reviewed, nothing is queued.

## 5. What a review posts

| Review outcome | Status (`refactorx/review`) |
|---|---|
| Finished; no new problem at or above the project's threshold | `succeeded` (the description still counts new problems) |
| A new problem reaches the threshold | `failed` |
| Not every check finished, or the review failed | `error` (never `succeeded`) |

- The status is posted on the pull request *update* (iteration) that was reviewed, so a branch
  policy resets it on the next push.
- Branch reviews post a commit status.
- The summary comment carries a hidden marker. refactorX edits it in place, or starts a new one
  if someone deleted it.

## 6. When something goes wrong

| What you see | Meaning and fix |
|---|---|
| "Azure DevOps did not accept this sign-in" when connecting | Wrong token, expired token, or missing Code: Read; or the Entra app is not added to the organisation |
| Organisation marked **Needs attention** | Azure DevOps stopped accepting refactorX's access during a review or refresh. Reviews and events stop until an admin chooses **Replace sign-in** (tested first) |
| "This Azure DevOps Server is older than Azure DevOps Server 2022" | Upgrade the Server; earlier versions are not supported |
| "This server may connect only to Azure DevOps Services" | The operator adds the Server host to `CRP_AZURE_DEVOPS_SERVER_HOSTS` |
| Repository card: "Azure DevOps does not yet tell refactorX about changes" | Service hooks could not be created; see section 4 |
| Throttling | refactorX waits as long as Azure DevOps asks (Retry-After, at most 30 seconds per wait) and retries a few times. Then the review fails with "could not be reached; run the review again later" |

Removing an organisation (**Repositories → Remove**):
- deletes the service hooks refactorX created;
- stops reviews of its repositories.

Earlier reviews and results stay. Disconnecting one project's repository deletes that
repository's hooks.

## 7. Not yet (later P13 slices)

- Inline comments on changed lines (S5).
- User stories and acceptance criteria from Azure Boards and Jira (S4).
- The SAP Commerce impact model (S2–S3).
- Copilot integration (S6).
- Opening fix pull requests on Azure DevOps (GitHub only today).
- Managed identity sign-in (planned with in-network deployments, S7).

## 8. Live check (trial organisation first, then the pilot)

Run these first in a test organisation you own, with the synthetic repository from `uv run crp-dev trial-repo` ([SANDBOX_TRIAL.md](SANDBOX_TRIAL.md)), then on the pilot.

Everything above is tested against the labelled fake Azure DevOps
(`crp_devtools.testing.fake_azure_devops`). These points are confirmed against the real service
before the connector is called verified (record results in `validation/P13_REPORT.md`):

1. Connect with an organisation-scoped token, and with an Entra app.
   - Token scope accepted: `499b84ac-…/.default`. Microsoft also documents
     `https://app.vssps.visualstudio.com/.default`.
2. The Items API ZIP at a commit (`path=/`, `$format=zip`): layout (root or one folder: both are
   handled) and size limits; whether `scopePath` is needed instead.
3. Service-hook creation with the `basicAuthUsername` / `basicAuthPassword` consumer inputs.
   Delivery of `git.pullrequest.created`, `git.pullrequest.updated` and `git.push` with the fields
   refactorX reads (repository and project ids, pull request id and status, ref updates).
4. A status with `iterationId` shown on the pull request, and an optional branch-policy status
   check on `refactorx/review`.
5. The summary thread created closed, edited in place, and not blocking "all comments resolved".
6. Azure DevOps Server 2022 with a token on api-version 7.0.
