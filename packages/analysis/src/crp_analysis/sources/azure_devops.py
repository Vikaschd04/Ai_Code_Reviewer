"""Azure DevOps client (P13 S1; ADR 0028): Azure DevOps Services and Azure DevOps Server.

What it does:
- signs in with a personal access token, or with a Microsoft Entra app (client credentials for
  the Azure DevOps resource; tokens kept in memory until shortly before they expire);
- reads repositories, branches, pull requests, merge bases, trees, blobs and the ZIP of an exact
  commit (the Items API), without running Git;
- posts statuses and one summary thread per pull request, edited in place;
- creates and deletes the service-hook subscriptions that tell refactorX about changes.

Service hooks are not signed. refactorX gives each organisation a random secret, sent by Azure
DevOps as basic authentication, and treats every event as a hint: the pull request is always
read again through the API before anything is reviewed.

Organisation URLs are limited to Azure DevOps Services (``dev.azure.com``, ``*.visualstudio.com``)
and to Azure DevOps Server hosts the operator listed, so an admin cannot point the server at
arbitrary internal addresses. Credentials are never logged or returned.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import io
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import IO, Any
from urllib.parse import quote, urlsplit

import httpx

from crp_analysis.sources import publication
from crp_analysis.sources.github import git_blob_id
from crp_analysis.sources.provider import (
    ArchiveRoot,
    Published,
    PullRequest,
    SourceAccessError,
    SourceConflictError,
    SourceError,
    SourceNotFoundError,
    SourceUnavailableError,
    TreeEntry,
)
from crp_core.config import is_loopback_host

logger = logging.getLogger(__name__)

SERVICES_API_VERSION = "7.1"
SERVER_API_VERSION = "7.0"  # Azure DevOps Server 2022
ENTRA_SCOPE = "499b84ac-1321-427f-aa17-267ca6975798/.default"  # the Azure DevOps resource
HOOK_USER = "refactorx"
HOOK_EVENTS = ("git.pullrequest.created", "git.pullrequest.updated", "git.push")
USER_AGENT = "refactorX"
SERVICES_HOSTS = ("dev.azure.com",)
SERVICES_SUFFIX = ".visualstudio.com"
SUMMARY_THREAD_CLOSED = 4  # a closed thread never counts against "resolve all comments"
_TOKEN_MARGIN_SECONDS = 300
_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
_MAX_RETRY_WAIT = 30.0
_CHUNK = 256 * 1024
_MAX_PAGES = 50


# -- errors ----------------------------------------------------------------------------------------


class AzureDevOpsError(SourceError):
    """An Azure DevOps request failed. ``code`` is stable; ``message`` is safe to show and log."""


class AzureDevOpsUnavailableError(AzureDevOpsError, SourceUnavailableError):
    """Azure DevOps could not be reached, failed or throttled refactorX; retry later."""


class AzureDevOpsAccessError(AzureDevOpsError, SourceAccessError):
    """Azure DevOps did not accept the credential, or it lacks a permission."""


class AzureDevOpsNotFoundError(AzureDevOpsError, SourceNotFoundError):
    """The project, repository, branch, pull request or commit does not exist (or is hidden)."""


class AzureDevOpsConflictError(AzureDevOpsError, SourceConflictError):
    """Azure DevOps refused the change."""


# -- organisation URLs and credentials -------------------------------------------------------------


def is_services(base_url: str) -> bool:
    host = (urlsplit(base_url).hostname or "").lower()
    return host in SERVICES_HOSTS or host.endswith(SERVICES_SUFFIX)


def normalise_url(value: str, server_hosts: tuple[str, ...]) -> str:
    """The organisation or collection URL an admin entered, checked and without a trailing slash.

    Raises ``ValueError`` with a plain message when it cannot be used.
    """
    text = value.strip().rstrip("/")
    parts = urlsplit(text)
    host = (parts.hostname or "").lower()
    if not host or parts.query or parts.fragment or parts.username or parts.password:
        raise ValueError(
            "Enter the address of the organisation or collection, for example "
            "https://dev.azure.com/your-organisation."
        )
    allowed_server = host in {h.lower() for h in server_hosts}
    if parts.scheme != "https" and not (
        parts.scheme == "http" and allowed_server and is_loopback_host(host)
    ):
        raise ValueError("The address must start with https://.")
    segments = [s for s in parts.path.split("/") if s]
    if host in SERVICES_HOSTS:
        if len(segments) != 1:
            raise ValueError(
                "For Azure DevOps Services use https://dev.azure.com/ followed by the "
                "organisation name only."
            )
    elif host.endswith(SERVICES_SUFFIX):
        if segments:
            raise ValueError(
                "For an organisation on visualstudio.com use https://organisation.visualstudio.com "
                "without a path."
            )
    elif not allowed_server:
        raise ValueError(
            "This server may connect only to Azure DevOps Services. To use Azure DevOps Server, "
            "the operator adds its host name to CRP_AZURE_DEVOPS_SERVER_HOSTS."
        )
    elif not segments:
        raise ValueError(
            "For Azure DevOps Server include the collection, for example "
            "https://devops.example.com/tfs/DefaultCollection."
        )
    path = "/" + "/".join(quote(s, safe="-._~%") for s in segments) if segments else ""
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{host}{port}{path}"


def account_name(base_url: str) -> str:
    """What people call the organisation or collection (its last path segment or host)."""
    parts = urlsplit(base_url)
    segments = [s for s in parts.path.split("/") if s]
    if segments:
        return segments[-1]
    return (parts.hostname or "").split(".")[0]


@dataclass(frozen=True, slots=True, repr=False)
class Credential:
    """How refactorX signs in. Stored only encrypted (``SecretBox``); ``repr`` hides it."""

    kind: str  # AzureDevOpsAuth: pat | service_principal
    token: str | None = None
    tenant_id: str | None = None
    client_id: str | None = None
    client_secret: str | None = None

    def __repr__(self) -> str:
        return f"Credential(kind={self.kind!r}, hint={self.hint()!r})"

    def validate(self) -> None:
        if self.kind == "pat":
            if not self.token or len(self.token.strip()) < 20:
                raise ValueError("Enter the personal access token.")
        elif self.kind == "service_principal":
            if not (self.tenant_id and self.client_id and self.client_secret):
                raise ValueError(
                    "Enter the Microsoft Entra tenant id, the app's client id and a client secret."
                )
            for value in (self.tenant_id, self.client_id):
                if not all(c.isalnum() or c in "-." for c in value) or len(value) > 64:
                    raise ValueError("The tenant id and client id are GUIDs or domain names.")
        else:
            raise ValueError("Choose a personal access token or a Microsoft Entra app.")

    def hint(self) -> str:
        """A safe reminder of which credential is saved (never enough to use it)."""
        if self.kind == "pat":
            return f"Token ending {(self.token or '')[-4:]}"
        return f"Entra app {(self.client_id or '')[:8]}…"

    def to_json(self) -> str:
        return json.dumps(
            {
                "kind": self.kind,
                "token": self.token,
                "tenant_id": self.tenant_id,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            }
        )

    @classmethod
    def from_json(cls, text: str) -> Credential:
        data = json.loads(text)
        return cls(
            kind=str(data["kind"]),
            token=data.get("token"),
            tenant_id=data.get("tenant_id"),
            client_id=data.get("client_id"),
            client_secret=data.get("client_secret"),
        )


def credential_context(workspace_id: object, base_url: str) -> str:
    """SecretBox associated data: a stored credential opens only for its workspace and URL."""
    return f"azure-devops-credential:{workspace_id}:{base_url}"


def hook_secret_context(workspace_id: object, base_url: str) -> str:
    return f"azure-devops-hook:{workspace_id}:{base_url}"


def verify_hook_auth(header: str | None, secret: str) -> bool:
    """Check the basic-auth header Azure DevOps sends with each service-hook event."""
    if not header or not header.lower().startswith("basic "):
        return False
    try:
        decoded = base64.b64decode(header[6:].strip(), validate=True).decode("utf-8")
    except binascii.Error, UnicodeDecodeError:
        return False
    user, sep, password = decoded.partition(":")
    if not sep:
        return False
    same_user = hmac.compare_digest(user.encode(), HOOK_USER.encode())
    same_secret = hmac.compare_digest(password.encode(), secret.encode())
    return same_user and same_secret


@dataclass(frozen=True, slots=True)
class HookEvent:
    """What refactorX uses from a service-hook event; everything else is ignored (a hint only)."""

    delivery: str  # subscription id + notification id: redelivery of the same event is a no-op
    event_type: str
    project_id: str | None
    repository_id: str | None
    pr_number: int | None
    pr_status: str | None
    pushed_refs: tuple[str, ...]


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def parse_event(payload: dict[str, Any]) -> HookEvent | None:
    subscription = str(payload.get("subscriptionId") or "")
    notification = payload.get("notificationId")
    event_type = str(payload.get("eventType") or "")
    if not subscription or notification is None or not event_type:
        return None
    resource = _dict(payload.get("resource"))
    repository = _dict(resource.get("repository"))
    project = _dict(repository.get("project"))
    number = resource.get("pullRequestId")
    refs = tuple(
        str(update.get("name"))
        for update in resource.get("refUpdates") or []
        if isinstance(update, dict) and update.get("name")
    )
    return HookEvent(
        delivery=f"{subscription[:40]}:{str(notification)[:20]}",
        event_type=event_type[:64],
        project_id=str(project["id"]) if project.get("id") else None,
        repository_id=str(repository["id"]) if repository.get("id") else None,
        pr_number=int(number) if isinstance(number, int) else None,
        pr_status=str(resource["status"]) if resource.get("status") else None,
        pushed_refs=refs,
    )


# -- client ----------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RepoRef:
    """One repository: its project and repository ids (GUIDs) and names for messages."""

    project_id: str
    repository_id: str
    full_name: str  # "Project/Repository"

    @property
    def path(self) -> str:
        return (
            f"/{quote(self.project_id, safe='')}/_apis/git/repositories/"
            f"{quote(self.repository_id, safe='')}"
        )


@dataclass(slots=True)
class _Token:
    value: str
    expires: float


@dataclass(slots=True)
class AzureDevOpsClient:
    """REST client for one organisation or collection with one credential."""

    base_url: str
    credential: Credential
    api_version: str | None = None
    authority_url: str = "https://login.microsoftonline.com"
    timeout: float = 30.0
    transport: httpx.AsyncBaseTransport | None = None
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    _http: httpx.AsyncClient = field(init=False)
    _token: _Token | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        self._http = httpx.AsyncClient(
            timeout=self.timeout,
            follow_redirects=False,
            transport=self.transport,
            headers={"User-Agent": USER_AGENT},
        )

    async def close(self) -> None:
        await self._http.aclose()

    # -- authentication ---------------------------------------------------------------------------

    async def _authorization(self) -> str:
        if self.credential.kind == "pat":
            raw = f":{self.credential.token or ''}".encode()
            return "Basic " + base64.b64encode(raw).decode("ascii")
        now = time.time()
        if self._token is None or self._token.expires - _TOKEN_MARGIN_SECONDS < now:
            self._token = await self._entra_token()
        return f"Bearer {self._token.value}"

    async def _entra_token(self) -> _Token:
        url = (
            f"{self.authority_url.rstrip('/')}/"
            f"{quote(self.credential.tenant_id or '', safe='')}/oauth2/v2.0/token"
        )
        try:
            response = await self._http.post(
                url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.credential.client_id or "",
                    "client_secret": self.credential.client_secret or "",
                    "scope": ENTRA_SCOPE,
                },
            )
        except httpx.HTTPError as exc:
            raise AzureDevOpsUnavailableError(
                "entra_unreachable",
                f"Microsoft Entra ID could not be reached ({type(exc).__name__}).",
            ) from exc
        if response.status_code >= 500:
            raise AzureDevOpsUnavailableError(
                "entra_unavailable", "Microsoft Entra ID did not answer; try again later."
            )
        if response.status_code != 200:
            raise AzureDevOpsAccessError(
                "entra_rejected",
                "Microsoft Entra ID did not accept the app's tenant, client id or secret.",
                response.status_code,
            )
        data = response.json()
        return _Token(str(data["access_token"]), time.time() + float(data.get("expires_in", 3600)))

    # -- requests ---------------------------------------------------------------------------------

    def _url(self, path: str) -> str:
        return self.base_url + path

    async def _send(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: Any = None,
        accept: str = "application/json",
        retry: bool = True,
    ) -> httpx.Response:
        attempts = 3 if retry else 1
        query = dict(params or {})
        query.setdefault("api-version", self.api_version or SERVICES_API_VERSION)
        for attempt in range(1, attempts + 1):
            headers = {"Authorization": await self._authorization(), "Accept": accept}
            try:
                response = await self._http.request(
                    method, self._url(path), params=query, json=body, headers=headers
                )
            except httpx.HTTPError as exc:
                if attempt == attempts:
                    raise AzureDevOpsUnavailableError(
                        "azure_devops_unreachable",
                        f"Azure DevOps could not be reached ({type(exc).__name__}).",
                    ) from exc
                await self.sleep(0.5 * attempt)
                continue
            if response.status_code in _RETRY_STATUSES and attempt < attempts:
                await self.sleep(self._retry_wait(response, attempt))
                continue
            return response
        raise AssertionError("unreachable")

    @staticmethod
    def _retry_wait(response: httpx.Response, attempt: int) -> float:
        try:
            wait = float(response.headers.get("retry-after") or 0.5 * attempt)
        except ValueError:
            wait = 0.5 * attempt
        return max(0.0, min(wait, _MAX_RETRY_WAIT))

    @staticmethod
    def _message(response: httpx.Response) -> str:
        try:
            data = response.json()
        except ValueError:
            return ""
        if isinstance(data, dict):
            return str(data.get("message") or "")[:200]
        return ""

    def _raise_for(self, response: httpx.Response, what: str) -> None:
        status = response.status_code
        if status == 203:  # Azure DevOps answers a rejected token with a sign-in page
            raise AzureDevOpsAccessError(
                "azure_devops_access_denied",
                f"{what}: Azure DevOps did not accept the credential.",
                status,
            )
        if status < 400:
            return
        message = self._message(response)
        detail = f"{what}: Azure DevOps answered {status}" + (f" ({message})" if message else "")
        if status == 400 and "out of range" in message.lower() and "version" in message.lower():
            raise AzureDevOpsError("api_version_unsupported", detail, status)
        if status == 429:
            raise AzureDevOpsUnavailableError("azure_devops_throttled", detail, status)
        if status >= 500:
            raise AzureDevOpsUnavailableError("azure_devops_unavailable", detail, status)
        if status in {401, 403}:
            raise AzureDevOpsAccessError("azure_devops_access_denied", detail, status)
        if status == 404:
            raise AzureDevOpsNotFoundError("azure_devops_not_found", detail, status)
        if status == 409:
            raise AzureDevOpsConflictError("azure_devops_conflict", detail, status)
        raise AzureDevOpsError("azure_devops_error", detail, status)

    async def _json(
        self,
        method: str,
        path: str,
        what: str,
        *,
        params: dict[str, Any] | None = None,
        body: Any = None,
    ) -> Any:
        response = await self._send(method, path, params=params, body=body, retry=method == "GET")
        self._raise_for(response, what)
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise AzureDevOpsAccessError(
                "azure_devops_access_denied",
                f"{what}: Azure DevOps answered with a page instead of data (sign-in required).",
            ) from exc

    async def _list(
        self, path: str, what: str, *, params: dict[str, Any] | None = None
    ) -> list[Any]:
        """Every item of a list, following continuation tokens."""
        items: list[Any] = []
        query = dict(params or {})
        for _ in range(_MAX_PAGES):
            response = await self._send("GET", path, params=query)
            self._raise_for(response, what)
            data = response.json()
            items.extend(data.get("value", []) if isinstance(data, dict) else data)
            token = response.headers.get("x-ms-continuationtoken")
            if not token:
                break
            query["continuationToken"] = token
        return items

    # -- organisation -----------------------------------------------------------------------------

    async def detect_api_version(self) -> str:
        """Test the credential and choose the REST version: 7.1 (Services), 7.0 (Server 2022)."""
        candidates = (SERVICES_API_VERSION, SERVER_API_VERSION)
        for version in candidates:
            self.api_version = version
            try:
                await self._json("GET", "/_apis/projects", "reading projects", params={"$top": 1})
            except AzureDevOpsError as exc:
                if exc.code == "api_version_unsupported":
                    continue
                raise
            return version
        raise AzureDevOpsError(
            "api_version_unsupported",
            "This Azure DevOps Server is older than Azure DevOps Server 2022, which refactorX "
            "needs.",
        )

    async def projects(self) -> list[dict[str, Any]]:
        return await self._list("/_apis/projects", "listing projects", params={"$top": 500})

    async def repositories(self) -> list[dict[str, Any]]:
        """Every Git repository the credential can read, across projects."""
        return await self._list("/_apis/git/repositories", "listing repositories")

    # -- one repository ---------------------------------------------------------------------------

    async def branch_head(self, repo: RepoRef, branch: str) -> str:
        refs = await self._list(
            f"{repo.path}/refs", f"branch {branch}", params={"filter": f"heads/{branch}"}
        )
        for ref in refs:  # the filter is a prefix match
            if ref.get("name") == f"refs/heads/{branch}":
                return str(ref["objectId"])
        raise AzureDevOpsNotFoundError("azure_devops_not_found", f"The branch {branch} is gone.")

    async def pull_request(self, repo: RepoRef, number: int) -> dict[str, Any]:
        return dict(
            await self._json("GET", f"{repo.path}/pullrequests/{number}", f"pull request {number}")
        )

    async def iterations(self, repo: RepoRef, number: int) -> list[dict[str, Any]]:
        return await self._list(
            f"{repo.path}/pullRequests/{number}/iterations", "listing pull request updates"
        )

    async def merge_base(self, repo: RepoRef, base: str, head: str) -> str:
        data = await self._json(
            "GET",
            f"{repo.path}/commits/{quote(head, safe='')}/mergebases",
            "finding the merge base",
            params={"otherCommitId": base},
        )
        items = data.get("value", []) if isinstance(data, dict) else data
        if not items:
            raise AzureDevOpsNotFoundError(
                "no_merge_base", "The pull request's branches have no common commit."
            )
        return str(items[0]["commitId"])

    async def commit_tree(self, repo: RepoRef, sha: str) -> str:
        data = await self._json("GET", f"{repo.path}/commits/{quote(sha, safe='')}", "commit")
        return str(data["treeId"])

    async def tree(self, repo: RepoRef, tree_sha: str) -> tuple[list[TreeEntry], bool]:
        data = await self._json(
            "GET",
            f"{repo.path}/trees/{quote(tree_sha, safe='')}",
            "listing the commit's files",
            params={"recursive": "true"},
        )
        entries = [
            TreeEntry(
                str(item["relativePath"]).lstrip("/"),
                str(item.get("mode") or "100644"),
                str(item.get("gitObjectType") or "blob"),
                str(item["objectId"]),
                item.get("size"),
            )
            for item in data.get("treeEntries", [])
        ]
        return entries, False

    async def _stream(
        self,
        path: str,
        params: dict[str, Any],
        accept: str,
        sink: IO[bytes],
        max_bytes: int,
        what: str,
    ) -> int:
        query = dict(params)
        query.setdefault("api-version", self.api_version or SERVICES_API_VERSION)
        headers = {"Authorization": await self._authorization(), "Accept": accept}
        written = 0
        try:
            async with self._http.stream(
                "GET", self._url(path), params=query, headers=headers
            ) as stream:
                if stream.status_code != 200:
                    await stream.aread()
                    self._raise_for(stream, what)
                    raise AzureDevOpsError(
                        "azure_devops_error", f"{what}: Azure DevOps answered {stream.status_code}"
                    )
                async for chunk in stream.aiter_bytes(_CHUNK):
                    written += len(chunk)
                    if written > max_bytes:
                        raise AzureDevOpsError(
                            "archive_too_large",
                            "The repository archive exceeds the upload size limit.",
                        )
                    sink.write(chunk)
        except httpx.HTTPError as exc:
            raise AzureDevOpsUnavailableError(
                "azure_devops_unreachable", f"{what} failed ({type(exc).__name__})."
            ) from exc
        return written

    async def blob(self, repo: RepoRef, sha: str, *, max_bytes: int) -> bytes:
        sink = io.BytesIO()
        try:
            await self._stream(
                f"{repo.path}/blobs/{quote(sha, safe='')}",
                {"$format": "octetstream"},
                "application/octet-stream",
                sink,
                max_bytes,
                "file content",
            )
        except AzureDevOpsError as exc:
            if exc.code == "archive_too_large":
                raise AzureDevOpsError(
                    "blob_too_large", "A file is larger than the per-file limit."
                ) from exc
            raise
        content = sink.getvalue()
        if git_blob_id(content) != sha:
            raise AzureDevOpsError("blob_mismatch", "A file Azure DevOps returned does not match.")
        return content

    async def download_archive(
        self, repo: RepoRef, sha: str, sink: IO[bytes], *, max_bytes: int
    ) -> int:
        """Stream the ZIP of the repository at an exact commit (Items API) into ``sink``."""
        return await self._stream(
            f"{repo.path}/items",
            {
                "path": "/",
                "versionDescriptor.version": sha,
                "versionDescriptor.versionType": "commit",
                "$format": "zip",
                "download": "true",
            },
            "application/zip",
            sink,
            max_bytes,
            "downloading the commit",
        )

    # -- publication ------------------------------------------------------------------------------

    async def post_pull_request_status(
        self, repo: RepoRef, number: int, payload: dict[str, Any]
    ) -> int:
        data = await self._json(
            "POST",
            f"{repo.path}/pullRequests/{number}/statuses",
            "posting the status",
            body=payload,
        )
        return int(data["id"])

    async def post_commit_status(self, repo: RepoRef, sha: str, payload: dict[str, Any]) -> int:
        data = await self._json(
            "POST",
            f"{repo.path}/commits/{quote(sha, safe='')}/statuses",
            "posting the status",
            body=payload,
        )
        return int(data["id"])

    async def upsert_summary(
        self, repo: RepoRef, number: int, content: str, thread_id: int | None
    ) -> int:
        """Edit refactorX's summary thread in place, or start one if it is gone."""
        base = f"{repo.path}/pullRequests/{number}/threads"
        if thread_id is not None:
            try:
                thread = await self._json("GET", f"{base}/{thread_id}", "reading the summary")
                comments = [
                    c
                    for c in (thread or {}).get("comments", [])
                    if not c.get("isDeleted") and int(c.get("parentCommentId") or 0) == 0
                ]
                if comments and not (thread or {}).get("isDeleted"):
                    await self._json(
                        "PATCH",
                        f"{base}/{thread_id}/comments/{int(comments[0]['id'])}",
                        "updating the summary",
                        body={"content": content},
                    )
                    return thread_id
            except AzureDevOpsNotFoundError:
                pass  # deleted on Azure DevOps: start a new thread
        data = await self._json(
            "POST",
            base,
            "posting the summary",
            body={
                "comments": [{"parentCommentId": 0, "content": content, "commentType": 1}],
                "status": SUMMARY_THREAD_CLOSED,
            },
        )
        return int(data["id"])

    # -- service hooks ----------------------------------------------------------------------------

    async def create_subscription(
        self, *, event_type: str, project_id: str, repository_id: str, url: str, secret: str
    ) -> str:
        data = await self._json(
            "POST",
            "/_apis/hooks/subscriptions",
            "creating a service hook",
            body={
                "publisherId": "tfs",
                "eventType": event_type,
                "resourceVersion": "1.0",
                "consumerId": "webHooks",
                "consumerActionId": "httpRequest",
                "publisherInputs": {"projectId": project_id, "repository": repository_id},
                "consumerInputs": {
                    "url": url,
                    "basicAuthUsername": HOOK_USER,
                    "basicAuthPassword": secret,
                    "resourceDetailsToSend": "all",
                    "messagesToSend": "none",
                    "detailedMessagesToSend": "none",
                },
            },
        )
        return str(data["id"])

    async def delete_subscription(self, subscription_id: str) -> None:
        try:
            await self._json(
                "DELETE",
                f"/_apis/hooks/subscriptions/{quote(subscription_id, safe='')}",
                "removing a service hook",
            )
        except AzureDevOpsNotFoundError:
            return


# -- the provider interface ------------------------------------------------------------------------


def _branch(ref: object) -> str:
    text = str(ref or "")
    return text[len("refs/heads/") :] if text.startswith("refs/heads/") else text


class AzureDevOpsRepository:
    """The provider interface (``RepositoryClient``) for one Azure Repos repository."""

    provider = "azure_devops"
    label = "Azure DevOps"
    archive_root: ArchiveRoot = "detect"

    def __init__(self, client: AzureDevOpsClient, repo: RepoRef) -> None:
        self.client = client
        self.repo = repo

    @property
    def full_name(self) -> str:
        return self.repo.full_name

    def web_url(self, number: int) -> str:
        project, _, name = self.repo.full_name.partition("/")
        return (
            f"{self.client.base_url}/{quote(project, safe='')}/_git/{quote(name, safe='')}"
            f"/pullrequest/{number}"
        )

    async def branch_head(self, branch: str) -> str:
        return await self.client.branch_head(self.repo, branch)

    async def pull_request(self, number: int) -> PullRequest:
        data = await self.client.pull_request(self.repo, number)
        status = str(data.get("status") or "")
        state = {"active": "open", "completed": "merged", "abandoned": "closed"}.get(status, status)
        head = (data.get("lastMergeSourceCommit") or {}).get("commitId")
        base = (data.get("lastMergeTargetCommit") or {}).get("commitId")
        if not head or not base:
            raise AzureDevOpsNotFoundError(
                "pull_request_not_ready", "Azure DevOps has not prepared this pull request yet."
            )
        author = data.get("createdBy") or {}
        return PullRequest(
            number=int(data["pullRequestId"]),
            state=state,
            title=str(data.get("title") or "")[:300],
            author=str(author.get("displayName") or author.get("uniqueName") or "") or None,
            url=self.web_url(number),
            head_sha=str(head),
            head_ref=_branch(data.get("sourceRefName")),
            base_sha=str(base),
            base_ref=_branch(data.get("targetRefName")),
            fork=bool(data.get("forkSource")),
            draft=bool(data.get("isDraft")),
        )

    async def merge_base(self, base: str, head: str) -> str:
        return await self.client.merge_base(self.repo, base, head)

    async def download_archive(self, sha: str, sink: IO[bytes], *, max_bytes: int) -> int:
        return await self.client.download_archive(self.repo, sha, sink, max_bytes=max_bytes)

    async def commit_tree(self, sha: str) -> str:
        return await self.client.commit_tree(self.repo, sha)

    async def tree(self, tree_sha: str) -> tuple[list[TreeEntry], bool]:
        return await self.client.tree(self.repo, tree_sha)

    async def blob(self, sha: str, *, max_bytes: int) -> bytes:
        return await self.client.blob(self.repo, sha, max_bytes=max_bytes)

    async def publish(
        self,
        info: dict[str, Any],
        result: dict[str, Any],
        threshold: str,
        link: str | None,
        previous: Published,
    ) -> Published:
        payload = publication.status_payload(info, result, threshold, link)
        number = info.get("pr_number")
        if number is None:
            status_id = await self.client.post_commit_status(
                self.repo, str(info["head_sha"]), payload
            )
            return Published(status_id, None)
        # The status belongs to the update (iteration) that was reviewed, so a branch policy
        # resets it when someone pushes again.
        for iteration in reversed(await self.client.iterations(self.repo, int(number))):
            commit = (iteration.get("sourceRefCommit") or {}).get("commitId")
            if commit == info.get("head_sha"):
                payload["iterationId"] = int(iteration["id"])
                break
        status_id = await self.client.post_pull_request_status(self.repo, int(number), payload)
        thread_id = await self.client.upsert_summary(
            self.repo,
            int(number),
            publication.comment_body(info, result, link),
            previous.summary_id,
        )
        return Published(status_id, thread_id)
