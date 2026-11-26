"""Labelled fake Azure DevOps for tests (REST subset, Entra sign-in, service hooks). Never use it
for real work.

It models what refactorX relies on (P13 S1; ADR 0028), closely enough that the real client, API
and worker code run unchanged:
- **Sign-in:** personal access tokens (basic authentication) and Microsoft Entra client
  credentials (a token endpoint under ``/_entra``). A rejected token gets Azure DevOps' sign-in
  page with status 203, as on the real service.
- **API versions:** 7.1 (Services) or only 7.0 (Server 2022); other versions are refused with
  Azure DevOps' "out of range" message.
- **Git objects:** real Git object ids (the commit model of ``fake_github.FakeRepo``), trees,
  blobs, merge bases and the Items API ZIP of an exact commit (files at the root, or inside one
  folder when ``archive_folder`` is set, so both layouts are tested).
- **Pull requests:** iterations (one per push), statuses, threads and comments; every write is
  recorded so tests can assert it.
- **Service hooks:** subscriptions created through the API, and deliveries to them with their
  basic-auth secret, in Azure DevOps' event format.

Failures can be injected (outages, throttling with Retry-After, missing permissions). Browser
tests drive it through ``/_fake/*`` control endpoints, which exist only in this double. It listens
on loopback only.
"""

from __future__ import annotations

import base64
import io
import itertools
import json
import secrets
import threading
import uuid
import zipfile
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import httpx

from crp_devtools.infra import LOOPBACK
from crp_devtools.testing.fake_github import FakeRepo, FileSpec

LABEL = "[Test Azure DevOps]"
SIGN_IN_PAGE = b"<html><body>Sign in to Azure DevOps (test double)</body></html>"


@dataclass
class AdoProject:
    id: str
    name: str


@dataclass
class AdoPull:
    number: int
    source: str
    target: str
    title: str
    author: str
    iterations: list[tuple[str, str]] = field(default_factory=list)  # (source sha, target sha)
    status: str = "active"  # active, completed, abandoned
    draft: bool = False
    fork: bool = False


@dataclass
class AdoRepo:
    id: str
    name: str
    project: AdoProject
    git: FakeRepo
    pulls: dict[int, AdoPull] = field(default_factory=dict)
    statuses: list[dict[str, Any]] = field(default_factory=list)
    threads: dict[int, dict[str, Any]] = field(default_factory=dict)

    @property
    def full_name(self) -> str:
        return f"{self.project.name}/{self.name}"

    def as_json(self, base: str) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "defaultBranch": f"refs/heads/{self.git.default_branch}",
            "project": {"id": self.project.id, "name": self.project.name},
            "webUrl": f"{base}/{self.project.name}/_git/{self.name}",
            "isDisabled": False,
        }


class _Reply(Exception):  # control flow inside the fake
    def __init__(self, status: int, payload: Any, headers: dict[str, str] | None = None) -> None:
        super().__init__(status)
        self.status = status
        self.payload = payload
        self.headers = headers or {}


class FakeAzureDevOps:
    """Thread-safe fake of one organisation (or Server collection); configure, then ``start()``."""

    def __init__(
        self,
        *,
        organisation: str = "contoso",
        pat: str | None = None,
        tenant_id: str = "11111111-2222-3333-4444-555555555555",
        client_id: str = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        client_secret: str | None = None,
        api_versions: tuple[str, ...] = ("7.0", "7.1"),
        archive_folder: str | None = None,
    ) -> None:
        self.organisation = organisation
        self.pat = pat or secrets.token_urlsafe(40)
        self.tenant_id = tenant_id
        self.client_id = client_id
        self.client_secret = client_secret or secrets.token_urlsafe(30)
        self.api_versions = api_versions
        self.archive_folder = archive_folder
        self.projects: dict[str, AdoProject] = {}
        self.repos: dict[str, AdoRepo] = {}
        self.subscriptions: dict[str, dict[str, Any]] = {}
        self.allow_hooks = True  # False: the identity may not create service hooks (403)
        self.allow_publish = True  # False: no "contribute to pull requests" permission (403)
        self.requests: list[dict[str, Any]] = []
        self.deliveries: list[dict[str, Any]] = []
        self._tokens: set[str] = set()
        self._failures: list[tuple[str, int, dict[str, str]]] = []
        self._ids = itertools.count(1000)
        self._notifications = itertools.count(1)
        self.lock = threading.RLock()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    # -- configuration -------------------------------------------------------------------------

    def add_project(self, name: str) -> AdoProject:
        project = AdoProject(str(uuid.uuid4()), name)
        self.projects[project.id] = project
        return project

    def add_repo(self, project: AdoProject, name: str, *, default_branch: str = "main") -> AdoRepo:
        git = FakeRepo(next(self._ids), project.name, name, default_branch=default_branch)
        repo = AdoRepo(str(uuid.uuid4()), name, project, git)
        self.repos[repo.id] = repo
        return repo

    def repo_by_name(self, full_name: str) -> AdoRepo:
        return next(r for r in self.repos.values() if r.full_name == full_name)

    def commit(
        self, repo: AdoRepo, branch: str, files: dict[str, FileSpec | None], **kwargs: Any
    ) -> str:
        """Commit on ``branch``; a new branch starts from the default branch, as in Git."""
        with self.lock:
            if branch not in repo.git.branches and "base" not in kwargs:
                kwargs["base"] = repo.git.branches.get(repo.git.default_branch)
            return repo.git.commit(branch, files, **kwargs)

    def push_pull(self, repo: AdoRepo, number: int, branch: str, title: str = "") -> AdoPull:
        """Open a pull request from ``branch``, or record a new iteration for its latest commit."""
        with self.lock:
            pull = repo.pulls.get(number)
            if pull is None:
                pull = AdoPull(
                    number, branch, repo.git.default_branch, title or f"Change {number}", "Dev"
                )
                repo.pulls[number] = pull
            source = repo.git.branches[pull.source]
            target = repo.git.branches[pull.target]
            if not pull.iterations or pull.iterations[-1][0] != source:
                pull.iterations.append((source, target))
            return pull

    def fail(
        self,
        path_part: str,
        status: int = 503,
        times: int = 1,
        headers: dict[str, str] | None = None,
    ) -> None:
        """The next ``times`` requests whose path contains ``path_part`` get ``status``."""
        with self.lock:
            self._failures.extend([(path_part.lower(), status, headers or {})] * times)

    def revoke(self) -> None:
        """The credential stops working (a revoked or expired token)."""
        with self.lock:
            self.pat = secrets.token_urlsafe(40)
            self._tokens.clear()

    @property
    def root_url(self) -> str:
        if self._server is None:
            raise RuntimeError("fake Azure DevOps is not running")
        return f"http://{LOOPBACK}:{self._server.server_address[1]}"

    @property
    def base_url(self) -> str:
        """The organisation URL an admin enters."""
        return f"{self.root_url}/{self.organisation}"

    @property
    def authority_url(self) -> str:
        return f"{self.root_url}/_entra"

    # -- server ---------------------------------------------------------------------------------

    def start(self) -> FakeAzureDevOps:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _dispatch(self, method: str) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                status, headers, payload = fake.handle(method, self.path, dict(self.headers), body)
                data = (
                    payload
                    if isinstance(payload, bytes)
                    else json.dumps(payload).encode()
                    if payload is not None
                    else b""
                )
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                if "Content-Type" not in headers:
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                self._dispatch("GET")

            def do_POST(self) -> None:
                self._dispatch("POST")

            def do_PATCH(self) -> None:
                self._dispatch("PATCH")

            def do_DELETE(self) -> None:
                self._dispatch("DELETE")

        self._server = ThreadingHTTPServer((LOOPBACK, 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    # -- request handling ---------------------------------------------------------------------

    def handle(
        self, method: str, raw_path: str, headers: dict[str, str], body: bytes
    ) -> tuple[int, dict[str, str], Any]:
        parts = urlsplit(raw_path)
        path, query = unquote(parts.path), parse_qs(parts.query)
        headers = {key.lower(): value for key, value in headers.items()}
        if path == "/_fake/deliver" and method == "POST":
            return self._control_deliver(json.loads(body or b"{}"))
        with self.lock:
            self.requests.append({"method": method, "path": path, "query": query})
            for index, (part, status, extra) in enumerate(self._failures):
                if part in path.lower():
                    del self._failures[index]
                    return status, extra, {"message": f"{LABEL} injected failure"}
            try:
                return self._route(method, path, query, headers, body)
            except _Reply as reply:
                return reply.status, reply.headers, reply.payload

    def _route(
        self,
        method: str,
        path: str,
        query: dict[str, list[str]],
        headers: dict[str, str],
        body: bytes,
    ) -> tuple[int, dict[str, str], Any]:
        segments = [s for s in path.split("/") if s]
        if segments[:1] == ["_fake"]:
            data = json.loads(body or b"{}") if method == "POST" else {}
            return self._control(method, segments[1:], query, data)
        if segments[:1] == ["_entra"]:
            return self._entra(segments[1:], body)
        if not segments or segments[0] != self.organisation:
            raise _Reply(404, {"message": f"{LABEL} unknown organisation"})
        self._authenticate(headers.get("authorization"))
        version = (query.get("api-version") or [""])[0]
        if version not in self.api_versions:
            raise _Reply(
                400,
                {
                    "message": f"The requested REST API version of {version} is out of range "
                    f"for this server. The latest REST API version this server supports is "
                    f"{self.api_versions[-1]}.",
                    "typeKey": "VssVersionOutOfRangeException",
                },
            )
        rest = segments[1:]
        data = json.loads(body) if body and method in {"POST", "PATCH"} else None
        lowered = [s.lower() for s in rest]
        if lowered == ["_apis", "projects"] and method == "GET":
            value = [{"id": p.id, "name": p.name} for p in self.projects.values()]
            return 200, {}, {"count": len(value), "value": value}
        if lowered == ["_apis", "git", "repositories"] and method == "GET":
            value = [r.as_json(self.base_url) for r in self.repos.values()]
            return 200, {}, {"count": len(value), "value": value}
        if lowered[:3] == ["_apis", "hooks", "subscriptions"]:
            return self._subscriptions(method, rest[3:], data)
        if len(rest) >= 5 and lowered[1:4] == ["_apis", "git", "repositories"]:
            repo = self.repos.get(rest[4])
            if repo is None or repo.project.id != rest[0]:
                raise _Reply(404, {"message": "TF401019: The Git repository does not exist."})
            return self._repo(method, repo, rest[5:], lowered[5:], query, data)
        raise _Reply(404, {"message": f"{LABEL} unknown endpoint {path}"})

    def _authenticate(self, auth: str | None) -> None:
        if not auth:
            raise _Reply(401, {"message": "TF400813: The user is not authorized."})
        scheme, _, value = auth.partition(" ")
        if scheme.lower() == "basic":
            try:
                decoded = base64.b64decode(value).decode()
            except ValueError:
                decoded = ""
            if decoded.partition(":")[2] == self.pat:
                return
        elif scheme.lower() == "bearer" and value in self._tokens:
            return
        raise _Reply(203, SIGN_IN_PAGE, {"Content-Type": "text/html; charset=utf-8"})

    def _entra(self, rest: list[str], body: bytes) -> tuple[int, dict[str, str], Any]:
        if rest != [self.tenant_id, "oauth2", "v2.0", "token"]:
            raise _Reply(400, {"error": "invalid_request", "error_description": "unknown tenant"})
        form = {k: v[0] for k, v in parse_qs(body.decode()).items()}
        if (
            form.get("grant_type") != "client_credentials"
            or form.get("client_id") != self.client_id
            or form.get("client_secret") != self.client_secret
        ):
            raise _Reply(401, {"error": "invalid_client"})
        if form.get("scope") != "499b84ac-1321-427f-aa17-267ca6975798/.default":
            raise _Reply(400, {"error": "invalid_scope"})
        token = secrets.token_urlsafe(32)
        self._tokens.add(token)
        return 200, {}, {"token_type": "Bearer", "expires_in": 3599, "access_token": token}

    # -- repositories -----------------------------------------------------------------------------

    def _repo(
        self,
        method: str,
        repo: AdoRepo,
        rest: list[str],
        lowered: list[str],
        query: dict[str, list[str]],
        data: Any,
    ) -> tuple[int, dict[str, str], Any]:
        git = repo.git
        if lowered == ["refs"] and method == "GET":
            prefix = "refs/" + (query.get("filter") or [""])[0]
            value = [
                {"name": f"refs/heads/{name}", "objectId": sha}
                for name, sha in sorted(git.branches.items())
                if f"refs/heads/{name}".startswith(prefix)
            ]
            return 200, {}, {"count": len(value), "value": value}
        if lowered[:1] == ["commits"] and len(rest) >= 2:
            sha = rest[1]
            if sha not in git.commits:
                raise _Reply(404, {"message": f"TF401175: The commit {sha} does not exist."})
            if lowered[2:] == ["mergebases"] and method == "GET":
                other = (query.get("otherCommitId") or [""])[0]
                if other not in git.commits:
                    raise _Reply(404, {"message": "TF401175: commit not found"})
                base = git.merge_base(other, sha)
                return 200, {}, {"count": 1, "value": [{"commitId": base}]}
            if lowered[2:] == ["statuses"] and method == "POST":
                return self._post_status(repo, data, commit=sha)
            if len(rest) == 2 and method == "GET":
                commit = git.commits[sha]
                return 200, {}, {"commitId": sha, "treeId": commit.tree, "comment": commit.message}
        if lowered[:1] == ["trees"] and len(rest) == 2 and method == "GET":
            if rest[1] not in git.trees:
                raise _Reply(404, {"message": "tree not found"})
            entries = [
                {
                    "objectId": item["sha"],
                    "relativePath": item["path"],
                    "mode": item["mode"].lstrip("0") if item["mode"] == "040000" else item["mode"],
                    "gitObjectType": item["type"],
                    **({"size": item["size"]} if "size" in item else {}),
                }
                for item in git.tree_listing(rest[1])
            ]
            return 200, {}, {"objectId": rest[1], "treeEntries": entries}
        if lowered[:1] == ["blobs"] and len(rest) == 2 and method == "GET":
            blob = git.blobs.get(rest[1])
            if blob is None:
                raise _Reply(404, {"message": "blob not found"})
            return 200, {"Content-Type": "application/octet-stream"}, blob
        if lowered == ["items"] and method == "GET":
            return self._archive(repo, query)
        if lowered[:1] == ["pullrequests"] and len(rest) >= 2:
            pull = repo.pulls.get(int(rest[1]))
            if pull is None:
                raise _Reply(
                    404, {"message": "TF401180: The requested pull request was not found."}
                )
            return self._pull(method, repo, pull, rest[2:], lowered[2:], data)
        raise _Reply(404, {"message": f"{LABEL} unknown repository endpoint"})

    def _archive(
        self, repo: AdoRepo, query: dict[str, list[str]]
    ) -> tuple[int, dict[str, str], Any]:
        def one(name: str) -> str:
            return (query.get(name) or [""])[0]

        if one("path") != "/" or one("$format") != "zip":
            raise _Reply(400, {"message": f"{LABEL} only the whole repository as a ZIP"})
        if one("versionDescriptor.versionType") != "commit":
            raise _Reply(400, {"message": f"{LABEL} only exact commits"})
        sha = one("versionDescriptor.version")
        commit = repo.git.commits.get(sha)
        if commit is None:
            raise _Reply(404, {"message": f"TF401175: The commit {sha} does not exist."})
        root = f"{self.archive_folder}/" if self.archive_folder else ""
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(commit.files):
                node = commit.files[path]
                if node.mode == "160000":
                    continue  # submodules are not in the archive
                info = zipfile.ZipInfo(root + path, date_time=(2026, 1, 1, 0, 0, 0))
                info.create_system = 3
                mode = {"100755": 0o100755, "120000": 0o120777}.get(node.mode, 0o100644)
                info.external_attr = mode << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, node.data or b"")
        return 200, {"Content-Type": "application/zip"}, buffer.getvalue()

    def _pull_json(self, repo: AdoRepo, pull: AdoPull) -> dict[str, Any]:
        source, target = pull.iterations[-1]
        data: dict[str, Any] = {
            "pullRequestId": pull.number,
            "status": pull.status,
            "title": pull.title,
            "isDraft": pull.draft,
            "createdBy": {"displayName": pull.author, "uniqueName": f"{pull.author}@example.test"},
            "sourceRefName": f"refs/heads/{pull.source}",
            "targetRefName": f"refs/heads/{pull.target}",
            "lastMergeSourceCommit": {"commitId": source},
            "lastMergeTargetCommit": {"commitId": target},
            "repository": repo.as_json(self.base_url),
        }
        if pull.fork:
            data["forkSource"] = {"name": f"refs/heads/{pull.source}"}
        return data

    def _pull(
        self,
        method: str,
        repo: AdoRepo,
        pull: AdoPull,
        rest: list[str],
        lowered: list[str],
        data: Any,
    ) -> tuple[int, dict[str, str], Any]:
        if not lowered and method == "GET":
            return 200, {}, self._pull_json(repo, pull)
        if lowered == ["iterations"] and method == "GET":
            value = [
                {
                    "id": index + 1,
                    "sourceRefCommit": {"commitId": source},
                    "targetRefCommit": {"commitId": target},
                }
                for index, (source, target) in enumerate(pull.iterations)
            ]
            return 200, {}, {"count": len(value), "value": value}
        if lowered == ["statuses"] and method == "POST":
            return self._post_status(repo, data, pull=pull)
        if lowered[:1] == ["threads"]:
            if not self.allow_publish and method != "GET":
                raise _Reply(
                    403, {"message": "TF401027: You need the Git 'ContributeToPullRequests'"}
                )
            if not lowered[1:] and method == "POST":
                thread_id = next(self._ids)
                comments = [
                    {
                        "id": index + 1,
                        "parentCommentId": int(c.get("parentCommentId") or 0),
                        "content": str(c.get("content") or ""),
                        "commentType": c.get("commentType"),
                    }
                    for index, c in enumerate(data.get("comments") or [])
                ]
                thread = {
                    "id": thread_id,
                    "pull": pull.number,
                    "status": data.get("status"),
                    "comments": comments,
                    "isDeleted": False,
                }
                repo.threads[thread_id] = thread
                return 200, {}, thread
            found = repo.threads.get(int(rest[1])) if len(rest) >= 2 else None
            if found is None or found["pull"] != pull.number:
                raise _Reply(404, {"message": "thread not found"})
            thread = found
            if len(lowered) == 2 and method == "GET":
                return 200, {}, thread
            if len(lowered) == 4 and lowered[2] == "comments" and method == "PATCH":
                comment = next((c for c in thread["comments"] if c["id"] == int(rest[3])), None)
                if comment is None:
                    raise _Reply(404, {"message": "comment not found"})
                comment["content"] = str(data.get("content") or "")
                comment["edited"] = True
                return 200, {}, comment
        raise _Reply(404, {"message": f"{LABEL} unknown pull request endpoint"})

    def _post_status(
        self, repo: AdoRepo, data: Any, *, pull: AdoPull | None = None, commit: str | None = None
    ) -> tuple[int, dict[str, str], Any]:
        if not self.allow_publish:
            raise _Reply(403, {"message": "TF401027: You need the Git 'GenericContribute'"})
        context = (data or {}).get("context") or {}
        if (data or {}).get("state") not in {
            "error",
            "failed",
            "notApplicable",
            "notSet",
            "pending",
            "succeeded",
        } or not context.get("name"):
            raise _Reply(400, {"message": "invalid status"})
        status = {
            "id": next(self._ids),
            **data,
            "pull": pull.number if pull else None,
            "commit": commit,
        }
        if (
            pull is not None
            and "iterationId" in data
            and not 1 <= int(data["iterationId"]) <= len(pull.iterations)
        ):
            raise _Reply(400, {"message": "unknown iteration"})
        repo.statuses.append(status)
        return 201, {}, status

    # -- service hooks ----------------------------------------------------------------------------

    def _subscriptions(
        self, method: str, rest: list[str], data: Any
    ) -> tuple[int, dict[str, str], Any]:
        if not self.allow_hooks:
            raise _Reply(403, {"message": "TF400813: You need 'Edit subscriptions' permission."})
        if method == "POST" and not rest:
            if data.get("consumerId") != "webHooks" or data.get("publisherId") != "tfs":
                raise _Reply(400, {"message": "unsupported consumer"})
            inputs = data.get("consumerInputs") or {}
            if not str(inputs.get("url", "")).startswith("http"):
                raise _Reply(400, {"message": "url required"})
            subscription_id = str(uuid.uuid4())
            self.subscriptions[subscription_id] = {"id": subscription_id, **data}
            return 200, {}, self.subscriptions[subscription_id]
        if method == "DELETE" and len(rest) == 1:
            if self.subscriptions.pop(rest[0], None) is None:
                raise _Reply(404, {"message": "subscription not found"})
            return 204, {}, None
        raise _Reply(404, {"message": f"{LABEL} unknown subscriptions endpoint"})

    def event_payload(
        self, subscription_id: str, event_type: str, repo: AdoRepo, number: int | None
    ) -> dict[str, Any]:
        repository = {
            "id": repo.id,
            "name": repo.name,
            "project": {"id": repo.project.id, "name": repo.project.name},
        }
        resource: dict[str, Any] = {"repository": repository}
        if event_type == "git.push":
            head = repo.git.branches[repo.git.default_branch]
            resource["refUpdates"] = [
                {"name": f"refs/heads/{repo.git.default_branch}", "newObjectId": head}
            ]
        elif number is not None:
            pull = repo.pulls[number]
            resource.update(self._pull_json(repo, pull))
        return {
            "subscriptionId": subscription_id,
            "notificationId": next(self._notifications),
            "id": str(uuid.uuid4()),
            "eventType": event_type,
            "publisherId": "tfs",
            "resource": resource,
            "resourceVersion": "1.0",
        }

    def deliver(
        self,
        event_type: str,
        repo: AdoRepo,
        number: int | None = None,
        *,
        password: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """Post an event to the subscription refactorX created for it (as Azure DevOps would)."""
        with self.lock:
            subscription = next(
                s
                for s in self.subscriptions.values()
                if s["eventType"] == event_type
                and (s.get("publisherInputs") or {}).get("repository") == repo.id
            )
            inputs = subscription["consumerInputs"]
            body = payload or self.event_payload(subscription["id"], event_type, repo, number)
            auth = (inputs["basicAuthUsername"], password or inputs["basicAuthPassword"])
            self.deliveries.append(body)
        return httpx.post(inputs["url"], json=body, auth=auth, timeout=30)

    # -- control endpoints (tests only) ---------------------------------------------------------

    def _control(
        self, method: str, rest: list[str], query: dict[str, list[str]], data: dict[str, Any]
    ) -> tuple[int, dict[str, str], Any]:
        if method == "GET" and rest == ["state"]:
            repo = self.repo_by_name((query.get("repo") or [""])[0])
            return (
                200,
                {},
                {
                    "statuses": repo.statuses,
                    "threads": list(repo.threads.values()),
                    "subscriptions": [
                        {"id": s["id"], "eventType": s["eventType"]}
                        for s in self.subscriptions.values()
                        if (s.get("publisherInputs") or {}).get("repository") == repo.id
                    ],
                    "branches": repo.git.branches,
                },
            )
        if method == "POST" and rest == ["commit"]:
            repo = self.repo_by_name(str(data["repo"]))
            files: dict[str, FileSpec | None] = {
                path: (None if content is None else str(content))
                for path, content in dict(data.get("files") or {}).items()
            }
            # "replace": {path: [old, new]} edits the file as it is on the branch (or main).
            start = repo.git.branches.get(str(data["branch"])) or repo.git.branches.get(
                repo.git.default_branch
            )
            for path, (old, new) in dict(data.get("replace") or {}).items():
                node = repo.git.commits[start].files.get(path) if start else None
                text = (node.data or b"").decode() if node is not None else ""
                if str(old) not in text:
                    return 409, {}, {"message": f"{LABEL} {path} does not contain the text"}
                files[path] = text.replace(str(old), str(new))
            base = data.get("base")
            kwargs: dict[str, Any] = {"message": str(data.get("message") or "change")}
            if base:
                kwargs["base"] = repo.git.branches.get(str(base), base)
            sha = self.commit(repo, str(data["branch"]), files, **kwargs)
            return 201, {}, {"sha": sha}
        if method == "POST" and rest == ["pull"]:
            repo = self.repo_by_name(str(data["repo"]))
            pull = self.push_pull(
                repo, int(data["number"]), str(data["branch"]), str(data.get("title") or "")
            )
            return 201, {}, {"number": pull.number, "iterations": len(pull.iterations)}
        return 404, {}, {"message": f"{LABEL} unknown control endpoint"}

    def _control_deliver(self, data: dict[str, Any]) -> tuple[int, dict[str, str], Any]:
        """Deliver an event outside the lock: refactorX calls back into this fake meanwhile."""
        repo = self.repo_by_name(str(data["repo"]))
        number = int(data["number"]) if data.get("number") is not None else None
        try:
            response = self.deliver(str(data["event"]), repo, number)
        except StopIteration:
            return 409, {}, {"message": f"{LABEL} no subscription for this event"}
        return response.status_code, {}, response.json()
