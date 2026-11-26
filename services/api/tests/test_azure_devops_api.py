"""Azure DevOps API boundaries (P13 S1; ADR 0028):
- connecting an organisation (tested credential, stored encrypted, never returned);
- URL rules;
- service hooks created on connect, or manual steps when not permitted;
- service-hook events (secret, idempotency, hints only);
- "needs attention" and replacing the credential;
- removal cleans up the hooks.

The labelled fake Azure DevOps stands in for dev.azure.com. No workflow runs here: reviews are
only recorded.
"""

from __future__ import annotations

import base64
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import func, select, update

from crp_core.db.models import CodeReview, GitDelivery, GitInstallation, Source
from crp_core.db.session import create_engine_from_settings, create_session_factory, transaction
from crp_devtools.testing.fake_azure_devops import AdoRepo, FakeAzureDevOps

from .conftest import BASE_URL, ApiFactory, ApiHarness
from .test_demo_and_sample import RecordingGateway

pytestmark = pytest.mark.integration


@pytest.fixture
def fake() -> Iterator[FakeAzureDevOps]:
    server = FakeAzureDevOps().start()
    project = server.add_project("Commerce")
    repo = server.add_repo(project, "shop")
    server.commit(repo, "main", {"core/Order.java": "class Order {}\n"})
    other = server.add_repo(server.add_project("Data"), "etl")
    server.commit(other, "main", {"etl.py": "print(1)\n"})
    try:
        yield server
    finally:
        server.stop()


async def _api(
    api_factory: ApiFactory,
    fake: FakeAzureDevOps,
    gateway: RecordingGateway | None = None,
    **extra: Any,
) -> ApiHarness:
    settings: dict[str, Any] = {
        "secrets_key": "k" * 48,
        "azure_devops_server_hosts": ("127.0.0.1",),
        "azure_devops_authority_url": fake.authority_url,
        "public_api_url": BASE_URL,
        **extra,
    }
    return await api_factory(gateway=gateway or RecordingGateway(), **settings)


def _workspace(api: ApiHarness) -> str:
    assert api.identity is not None
    return str(api.identity.workspace_id)


async def _db(api: ApiHarness, statement: Any) -> Any:
    engine = create_engine_from_settings(api.settings)
    try:
        async with transaction(create_session_factory(engine)) as session:
            result = await session.execute(statement)
            return result.all() if statement.is_select else None
    finally:
        await engine.dispose()


async def _connect(api: ApiHarness, fake: FakeAzureDevOps, **body: Any) -> Any:
    return await api.client.post(
        f"/v1/workspaces/{_workspace(api)}/azure-devops/connections",
        json={"url": fake.base_url, "auth_kind": "pat", "token": fake.pat, **body},
        headers=api.auth,
    )


async def _project(api: ApiHarness, repository_id: str) -> tuple[str, Any]:
    created = await api.client.post(
        "/v1/projects",
        json={"workspace_id": _workspace(api), "name": f"Shop {uuid.uuid4().hex[:6]}"},
        headers=api.auth,
    )
    assert created.status_code == 201, created.text
    project = created.json()["id"]
    connected = await api.client.put(
        f"/v1/projects/{project}/git-connection",
        json={"repository_id": repository_id},
        headers=api.auth,
    )
    assert connected.status_code == 201, connected.text
    return project, connected.json()


def _auth(password: str, user: str = "refactorx") -> dict[str, str]:
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


async def _event(
    api: ApiHarness,
    fake: FakeAzureDevOps,
    installation: str,
    event_type: str,
    repo: AdoRepo,
    number: int | None = None,
    *,
    password: str | None = None,
    payload: dict[str, Any] | None = None,
) -> Any:
    subscription = next(s for s in fake.subscriptions.values() if s["eventType"] == event_type)
    body = payload or fake.event_payload(subscription["id"], event_type, repo, number)
    secret = password or subscription["consumerInputs"]["basicAuthPassword"]
    return await api.client.post(
        f"/v1/azure-devops/hooks/{installation}", json=body, headers=_auth(secret)
    )


async def test_connecting_tests_the_credential_and_never_returns_it(
    api_factory: ApiFactory, fake: FakeAzureDevOps
) -> None:
    no_secrets = await api_factory(gateway=RecordingGateway())
    status = await no_secrets.client.get("/v1/azure-devops/status", headers=no_secrets.auth)
    assert status.json()["available"] is False
    refused = await _connect(no_secrets, fake)
    assert refused.status_code == 503 and refused.json()["code"] == "secrets_unavailable"

    api = await _api(api_factory, fake)
    status = await api.client.get("/v1/azure-devops/status", headers=api.auth)
    assert status.json() == {
        "available": True,
        "reason": None,
        "server_hosts": ["127.0.0.1"],
        "hook_address_known": True,
    }
    bad_url = await _connect(api, fake, url="https://evil.example.com/tfs/c")
    assert bad_url.status_code == 400 and bad_url.json()["code"] == "invalid_url"
    wrong = await _connect(api, fake, token="x" * 52)
    assert wrong.status_code == 400 and wrong.json()["code"] == "credential_rejected"
    short = await _connect(api, fake, token="abc")
    assert short.status_code == 400 and short.json()["code"] == "invalid_credential"
    assert await _db(api, select(func.count()).select_from(GitInstallation)) == [(0,)]

    created = await _connect(api, fake)
    assert created.status_code == 201, created.text
    data = created.json()
    assert fake.pat not in created.text
    assert data["provider"] == "azure_devops" and data["url"] == fake.base_url
    assert data["api_version"] == "7.1" and data["auth_kind"] == "pat"
    assert data["credential_hint"] == f"Token ending {fake.pat[-4:]}"
    assert sorted((r["full_name"], r["default_branch"]) for r in data["repositories"]) == [
        ("Commerce/shop", "main"),
        ("Data/etl", "main"),
    ]
    stored = await _db(
        api, select(GitInstallation.credential_ciphertext, GitInstallation.hook_secret_ciphertext)
    )
    assert all(v.startswith("v1.") and fake.pat not in v for v in stored[0])
    again = await _connect(api, fake)
    assert again.status_code == 409 and again.json()["code"] == "already_connected"
    listed = await api.client.get(
        f"/v1/workspaces/{_workspace(api)}/github/installations", headers=api.auth
    )
    assert [i["provider"] for i in listed.json()["items"]] == ["azure_devops"]
    assert fake.pat not in listed.text


async def test_an_entra_app_can_connect_and_a_wrong_secret_is_refused(
    api_factory: ApiFactory, fake: FakeAzureDevOps
) -> None:
    api = await _api(api_factory, fake)
    app = {
        "auth_kind": "service_principal",
        "tenant_id": fake.tenant_id,
        "client_id": fake.client_id,
    }
    wrong = await _connect(api, fake, token=None, **app, client_secret="nope")
    assert wrong.status_code == 400 and "did not accept" in wrong.json()["message"]
    created = await _connect(api, fake, token=None, **app, client_secret=fake.client_secret)
    assert created.status_code == 201, created.text
    assert created.json()["credential_hint"] == f"Entra app {fake.client_id[:8]}…"
    assert fake.client_secret not in created.text


async def test_connecting_a_repository_creates_service_hooks_and_events_queue_reviews(
    api_factory: ApiFactory, fake: FakeAzureDevOps
) -> None:
    gateway = RecordingGateway()
    api = await _api(api_factory, fake, gateway)
    organisation = (await _connect(api, fake)).json()
    installation = organisation["id"]
    shop = fake.repo_by_name("Commerce/shop")
    repository = next(r for r in organisation["repositories"] if r["full_name"] == "Commerce/shop")
    project, connection = await _project(api, repository["id"])
    assert connection["provider"] == "azure_devops"
    assert connection["hooks"]["state"] == "ready" and connection["hooks"]["url"] is None
    assert sorted(s["eventType"] for s in fake.subscriptions.values()) == [
        "git.pullrequest.created",
        "git.pullrequest.updated",
        "git.push",
    ]
    hook = next(iter(fake.subscriptions.values()))
    assert hook["consumerInputs"]["url"] == f"{BASE_URL}/v1/azure-devops/hooks/{installation}"
    modes = await _db(api, select(Source.mode).where(Source.project_id == uuid.UUID(project)))
    assert modes == [("azure_devops",)]
    first_review = len(gateway.git_reviews)  # the connect review of the default branch

    fake.commit(shop, "feature/pay", {"core/Pay.java": "class Pay {}\n"})
    fake.push_pull(shop, 12, "feature/pay", "Add payments")
    forged = await _event(
        api, fake, installation, "git.pullrequest.created", shop, 12, password="guess" * 8
    )
    assert forged.status_code == 401
    unknown = await api.client.post(
        f"/v1/azure-devops/hooks/{uuid.uuid4()}", json={}, headers=_auth("x" * 40)
    )
    assert unknown.status_code == 401  # same answer as a wrong secret
    assert await _db(api, select(func.count()).select_from(GitDelivery)) == [(0,)]

    subscription = next(
        s for s in fake.subscriptions.values() if s["eventType"] == "git.pullrequest.created"
    )
    payload = fake.event_payload(subscription["id"], "git.pullrequest.created", shop, 12)
    accepted = await _event(
        api, fake, installation, "git.pullrequest.created", shop, payload=payload
    )
    assert accepted.status_code == 202, accepted.text
    assert accepted.json()["detail"] == "pull request review queued"
    duplicate = await _event(
        api, fake, installation, "git.pullrequest.created", shop, payload=payload
    )
    assert duplicate.json()["outcome"] == "duplicate"
    secret = subscription["consumerInputs"]["basicAuthPassword"]
    for body in (b"not json", b'{"eventType": "git.push"}'):  # e.g. Azure DevOps' "Test"
        sample = await api.client.post(
            f"/v1/azure-devops/hooks/{installation}", content=body, headers=_auth(secret)
        )
        assert sample.status_code == 200 and sample.json()["outcome"] == "ignored"
    assert len(gateway.git_reviews) == first_review + 1

    # An "updated" event for a commit already reviewed (a vote, a reviewer) queues nothing.
    head = shop.git.branches["feature/pay"]
    await _db(
        api,
        update(CodeReview)
        .where(CodeReview.pr_number == 12)
        .values(head_sha=head, state="SUCCEEDED"),
    )
    vote = await _event(api, fake, installation, "git.pullrequest.updated", shop, 12)
    assert vote.json()["detail"] == "this commit of the pull request is already reviewed"
    fake.commit(shop, "feature/pay", {"core/Pay.java": "class Pay { int a; }\n"})
    fake.push_pull(shop, 12, "feature/pay")
    pushed = await _event(api, fake, installation, "git.pullrequest.updated", shop, 12)
    assert pushed.json()["outcome"] == "accepted"

    other_branch = fake.event_payload(
        next(s["id"] for s in fake.subscriptions.values() if s["eventType"] == "git.push"),
        "git.push",
        shop,
        None,
    )
    other_branch["resource"]["refUpdates"] = [{"name": "refs/heads/feature/pay"}]
    ignored = await _event(api, fake, installation, "git.push", shop, payload=other_branch)
    assert ignored.json()["detail"] == "only pushes to the default branch are reviewed"
    main = await _event(api, fake, installation, "git.push", shop)
    assert main.json()["detail"] == "default branch review queued"

    shop.pulls[12].status = "completed"
    closed = await _event(api, fake, installation, "git.pullrequest.updated", shop, 12)
    assert closed.json()["detail"] == "pull request closed; its reviews stop"

    reviews = await api.client.get(f"/v1/projects/{project}/code-reviews", headers=api.auth)
    assert {r["provider"] for r in reviews.json()["items"]} == {"azure_devops"}

    gone = await api.client.delete(f"/v1/projects/{project}/git-connection", headers=api.auth)
    assert gone.status_code == 204 and fake.subscriptions == {}


async def test_without_permission_for_service_hooks_the_manual_steps_are_shown(
    api_factory: ApiFactory, fake: FakeAzureDevOps
) -> None:
    api = await _api(api_factory, fake)
    organisation = (await _connect(api, fake)).json()
    fake.allow_hooks = False
    repository = next(r for r in organisation["repositories"] if r["full_name"] == "Commerce/shop")
    project, connection = await _project(api, repository["id"])
    hooks = connection["hooks"]
    assert hooks["state"] == "manual" and "service hooks" in hooks["reason"]
    assert hooks["url"] == f"{BASE_URL}/v1/azure-devops/hooks/{organisation['id']}"
    assert hooks["username"] == "refactorx" and fake.subscriptions == {}
    secret = await api.client.get(
        f"/v1/workspaces/{_workspace(api)}/azure-devops/connections/{organisation['id']}"
        "/hook-secret",
        headers=api.auth,
    )
    assert secret.status_code == 200 and len(secret.json()["password"]) >= 40
    assert "hook-secret" not in str(connection)  # the secret is never in ordinary responses
    fake.allow_hooks = True
    retried = await api.client.post(
        f"/v1/projects/{project}/git-connection/hooks", headers=api.auth
    )
    assert retried.json()["hooks"]["state"] == "ready" and len(fake.subscriptions) == 3


async def test_a_rejected_credential_needs_attention_until_it_is_replaced(
    api_factory: ApiFactory, fake: FakeAzureDevOps
) -> None:
    api = await _api(api_factory, fake)
    organisation = (await _connect(api, fake)).json()
    base = f"/v1/workspaces/{_workspace(api)}/azure-devops/connections/{organisation['id']}"
    repository = next(r for r in organisation["repositories"] if r["full_name"] == "Commerce/shop")
    project, _ = await _project(api, repository["id"])
    fake.revoke()
    synced = await api.client.post(f"{base}/sync", headers=api.auth)
    assert synced.status_code == 200 and "stopped accepting" in synced.json()["attention"]
    connection = await api.client.get(f"/v1/projects/{project}/git-connection", headers=api.auth)
    assert connection.json()["status"] == "needs_attention"
    review = await api.client.post(
        f"/v1/projects/{project}/code-reviews", json={"kind": "branch"}, headers=api.auth
    )
    assert review.status_code == 409 and review.json()["code"] == "needs_attention"
    shop = fake.repo_by_name("Commerce/shop")
    hook = await _event(api, fake, organisation["id"], "git.push", shop)
    assert hook.json()["detail"] == "the connection needs attention"

    wrong = await api.client.put(
        f"{base}/credential", json={"auth_kind": "pat", "token": "y" * 52}, headers=api.auth
    )
    assert wrong.status_code == 400
    fixed = await api.client.put(
        f"{base}/credential", json={"auth_kind": "pat", "token": fake.pat}, headers=api.auth
    )
    assert fixed.status_code == 200 and fixed.json()["attention"] is None
    connection = await api.client.get(f"/v1/projects/{project}/git-connection", headers=api.auth)
    assert connection.json()["status"] == "active"

    removed = await api.client.delete(base, headers=api.auth)
    assert removed.status_code == 204 and fake.subscriptions == {}
    assert await _db(api, select(func.count()).select_from(GitInstallation)) == [(0,)]
    github_route = await api.client.delete(
        f"/v1/workspaces/{_workspace(api)}/github/installations/{organisation['id']}",
        headers=api.auth,
    )
    assert github_route.status_code == 404
