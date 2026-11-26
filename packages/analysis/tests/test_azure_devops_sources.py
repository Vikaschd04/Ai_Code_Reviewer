"""Azure DevOps sources (P13 S1; ADR 0028): organisation URLs, sign-in with a token or a Microsoft
Entra app, API versions (Services 7.1, Server 2022 7.0), reading pull requests and exact commits
without Git, throttling, publication (status on the reviewed update, one summary thread edited in
place) and service hooks. The client runs against the labelled fake Azure DevOps
(``crp_devtools.testing.fake_azure_devops``); no real Azure DevOps is contacted."""

from __future__ import annotations

import base64
import io
import zipfile
from collections.abc import AsyncIterator, Iterator

import pytest

from crp_analysis.sources.azure_devops import (
    AzureDevOpsAccessError,
    AzureDevOpsClient,
    AzureDevOpsNotFoundError,
    AzureDevOpsRepository,
    AzureDevOpsUnavailableError,
    Credential,
    RepoRef,
    account_name,
    normalise_url,
    parse_event,
    verify_hook_auth,
)
from crp_analysis.sources.github import git_blob_id
from crp_analysis.sources.provider import Published, SourceAccessError, SourceUnavailableError
from crp_analysis.zip_intake import wrapped_in_root
from crp_devtools.testing.fake_azure_devops import AdoRepo, FakeAzureDevOps

SERVICES = "https://dev.azure.com/contoso"


@pytest.fixture
def fake() -> Iterator[FakeAzureDevOps]:
    server = FakeAzureDevOps().start()
    try:
        yield server
    finally:
        server.stop()


@pytest.fixture
def shop(fake: FakeAzureDevOps) -> AdoRepo:
    project = fake.add_project("Commerce")
    repo = fake.add_repo(project, "shop")
    fake.commit(repo, "main", {"README.md": "# Shop\n", "core/Order.java": "class Order {}\n"})
    return repo


def _client(
    fake: FakeAzureDevOps, credential: Credential | None = None, waits: list[float] | None = None
) -> AzureDevOpsClient:
    recorded = waits if waits is not None else []

    async def sleep(seconds: float) -> None:
        recorded.append(seconds)

    return AzureDevOpsClient(
        fake.base_url,
        credential or Credential("pat", token=fake.pat),
        authority_url=fake.authority_url,
        sleep=sleep,
    )


@pytest.fixture
async def client(fake: FakeAzureDevOps) -> AsyncIterator[AzureDevOpsClient]:
    client = _client(fake)
    try:
        yield client
    finally:
        await client.close()


def _ref(repo: AdoRepo) -> RepoRef:
    return RepoRef(repo.project.id, repo.id, repo.full_name)


# -- organisation URLs and credentials -------------------------------------------------------------


def test_only_azure_devops_services_and_listed_server_hosts_are_accepted() -> None:
    assert normalise_url(" https://dev.azure.com/Contoso/ ", ()) == "https://dev.azure.com/Contoso"
    assert (
        normalise_url("https://contoso.visualstudio.com", ()) == "https://contoso.visualstudio.com"
    )
    assert (
        normalise_url("https://devops.example.com/tfs/DefaultCollection", ("devops.example.com",))
        == "https://devops.example.com/tfs/DefaultCollection"
    )
    assert account_name("https://devops.example.com/tfs/DefaultCollection") == "DefaultCollection"
    assert account_name("https://contoso.visualstudio.com") == "contoso"
    refused = [
        ("https://devops.example.com/tfs/DefaultCollection", ()),  # Server host not listed
        ("http://dev.azure.com/contoso", ()),  # plain HTTP
        ("https://dev.azure.com/contoso?x=1", ()),
        ("https://dev.azure.com/contoso/project", ()),  # a project, not the organisation
        ("https://dev.azure.com", ()),
        ("https://user:secret@dev.azure.com/contoso", ()),
        ("https://devops.example.com", ("devops.example.com",)),  # no collection
        ("http://10.0.0.5/tfs/c", ("10.0.0.5",)),  # http only for loopback test servers
        ("https://169.254.169.254/latest", ()),
    ]
    for url, hosts in refused:
        with pytest.raises(ValueError):
            normalise_url(url, hosts)


def test_credentials_never_show_their_secret() -> None:
    pat = Credential("pat", token="x" * 48 + "WXYZ")
    app = Credential(
        "service_principal", tenant_id="tenant-1", client_id="0123456789abcdef", client_secret="s3"
    )
    assert pat.hint() == "Token ending WXYZ" and "xxxx" not in repr(pat)
    assert app.hint() == "Entra app 01234567…" and "s3" not in repr(app)
    assert Credential.from_json(app.to_json()) == app
    with pytest.raises(ValueError):
        Credential("pat", token="short").validate()
    with pytest.raises(ValueError):
        Credential("service_principal", tenant_id="t", client_id="c").validate()
    with pytest.raises(ValueError):
        Credential(
            "service_principal", tenant_id="a/b", client_id="c", client_secret="s"
        ).validate()


def test_service_hook_events_need_the_secret_and_are_read_as_hints_only() -> None:
    secret = "s" * 40
    good = "Basic " + base64.b64encode(f"refactorx:{secret}".encode()).decode()
    assert verify_hook_auth(good, secret)
    for header in (
        None,
        "Bearer abc",
        "Basic " + base64.b64encode(f"someone:{secret}".encode()).decode(),
        "Basic " + base64.b64encode(b"refactorx:wrong").decode(),
        "Basic not-base64!",
    ):
        assert not verify_hook_auth(header, secret)
    event = parse_event(
        {
            "subscriptionId": "sub-1",
            "notificationId": 7,
            "eventType": "git.pullrequest.updated",
            "resource": {
                "pullRequestId": 12,
                "status": "active",
                "repository": {"id": "repo-1", "project": {"id": "proj-1"}},
            },
        }
    )
    assert event is not None
    assert (event.delivery, event.repository_id, event.project_id, event.pr_number) == (
        "sub-1:7",
        "repo-1",
        "proj-1",
        12,
    )
    assert parse_event({"eventType": "git.push"}) is None  # no subscription or notification


# -- reading -----------------------------------------------------------------------------------------


async def test_services_read_a_pull_request_and_its_exact_commits_without_git(
    fake: FakeAzureDevOps, shop: AdoRepo, client: AzureDevOpsClient
) -> None:
    assert await client.detect_api_version() == "7.1"
    listed = await client.repositories()
    assert [(r["name"], r["project"]["name"], r["defaultBranch"]) for r in listed] == [
        ("shop", "Commerce", "refs/heads/main")
    ]
    fake.commit(shop, "feature/pay", {"core/Pay.java": "class Pay {}\n"})
    fake.push_pull(shop, 12, "feature/pay", "Add payments")
    repo = AzureDevOpsRepository(client, _ref(shop))
    pull = await repo.pull_request(12)
    assert (pull.state, pull.head_ref, pull.base_ref, pull.title) == (
        "open",
        "feature/pay",
        "main",
        "Add payments",
    )
    assert pull.url == f"{fake.base_url}/Commerce/_git/shop/pullrequest/12"
    assert pull.head_sha == shop.git.branches["feature/pay"]
    assert await repo.merge_base(pull.base_sha, pull.head_sha) == shop.git.branches["main"]
    assert await repo.branch_head("main") == shop.git.branches["main"]
    with pytest.raises(AzureDevOpsNotFoundError):
        await repo.branch_head("mai")  # the filter is a prefix: only exact names count

    entries, truncated = await repo.tree(await repo.commit_tree(pull.head_sha))
    files = {e.path: e for e in entries if e.kind == "blob"}
    assert set(files) == {"README.md", "core/Order.java", "core/Pay.java"} and not truncated
    blob = await repo.blob(files["core/Pay.java"].sha, max_bytes=1000)
    assert blob == b"class Pay {}\n" and git_blob_id(blob) == files["core/Pay.java"].sha

    sink = io.BytesIO()
    size = await repo.download_archive(pull.head_sha, sink, max_bytes=1_000_000)
    assert size == len(sink.getvalue())
    with zipfile.ZipFile(io.BytesIO(sink.getvalue())) as archive:
        assert sorted(archive.namelist()) == ["README.md", "core/Order.java", "core/Pay.java"]
    sink.seek(0)
    assert not wrapped_in_root(sink, list(files))
    with pytest.raises(Exception, match="size limit"):
        await repo.download_archive(pull.head_sha, io.BytesIO(), max_bytes=10)


async def test_an_archive_wrapped_in_a_folder_is_detected_against_the_tree(
    fake: FakeAzureDevOps, shop: AdoRepo, client: AzureDevOpsClient
) -> None:
    fake.archive_folder = "shop"
    head = shop.git.branches["main"]
    sink = io.BytesIO()
    await client.download_archive(_ref(shop), head, sink, max_bytes=1_000_000)
    sink.seek(0)
    assert wrapped_in_root(sink, ["README.md", "core/Order.java"])
    # A repository whose files all live in one folder is not "wrapped".
    assert not wrapped_in_root(sink, ["shop/README.md", "shop/core/Order.java"])


async def test_server_2022_gets_api_version_7_0() -> None:
    server = FakeAzureDevOps(organisation="DefaultCollection", api_versions=("7.0",)).start()
    try:
        client = _client(server)
        assert await client.detect_api_version() == "7.0"
        assert client.api_version == "7.0"
        old = FakeAzureDevOps(api_versions=("6.0",)).start()
        try:
            legacy = _client(old)
            with pytest.raises(Exception, match="older than Azure DevOps Server 2022"):
                await legacy.detect_api_version()
            await legacy.close()
        finally:
            old.stop()
        await client.close()
    finally:
        server.stop()


async def test_an_entra_app_signs_in_once_and_reuses_its_token(
    fake: FakeAzureDevOps, shop: AdoRepo
) -> None:
    app = Credential(
        "service_principal",
        tenant_id=fake.tenant_id,
        client_id=fake.client_id,
        client_secret=fake.client_secret,
    )
    client = _client(fake, app)
    try:
        await client.detect_api_version()
        await client.repositories()
        token_calls = [r for r in fake.requests if r["path"].startswith("/_entra/")]
        assert len(token_calls) == 1
    finally:
        await client.close()
    wrong = _client(
        fake,
        Credential(
            "service_principal",
            tenant_id=fake.tenant_id,
            client_id=fake.client_id,
            client_secret="x",
        ),
    )
    try:
        with pytest.raises(AzureDevOpsAccessError) as info:
            await wrong.repositories()
        assert info.value.code == "entra_rejected"
    finally:
        await wrong.close()


async def test_a_revoked_token_is_an_access_error_never_retried(
    fake: FakeAzureDevOps, shop: AdoRepo, client: AzureDevOpsClient
) -> None:
    fake.revoke()  # Azure DevOps answers with its sign-in page and status 203
    with pytest.raises(SourceAccessError) as info:
        await client.repositories()
    assert info.value.code == "azure_devops_access_denied"
    assert len([r for r in fake.requests if r["path"].endswith("/repositories")]) == 1


async def test_throttling_waits_for_retry_after_then_gives_up(
    fake: FakeAzureDevOps, shop: AdoRepo
) -> None:
    waits: list[float] = []
    client = _client(fake, waits=waits)
    try:
        fake.fail("/_apis/git/repositories", 429, times=1, headers={"Retry-After": "7"})
        assert len(await client.repositories()) == 1
        assert waits == [7.0]
        fake.fail("/_apis/git/repositories", 503, times=3)
        with pytest.raises(SourceUnavailableError):
            await client.repositories()
        fake.fail("/_apis/git/repositories", 429, times=1, headers={"Retry-After": "3600"})
        await client.repositories()
        assert waits[-1] == 30.0  # bounded wait
    finally:
        await client.close()


# -- publication -------------------------------------------------------------------------------------


async def test_the_status_marks_the_reviewed_update_and_the_summary_is_edited_in_place(
    fake: FakeAzureDevOps, shop: AdoRepo, client: AzureDevOpsClient
) -> None:
    fake.commit(shop, "feature/pay", {"core/Pay.java": "class Pay {}\n"})
    fake.push_pull(shop, 12, "feature/pay")
    first_head = shop.git.branches["feature/pay"]
    fake.commit(shop, "feature/pay", {"core/Pay.java": "class Pay { int a; }\n"})
    fake.push_pull(shop, 12, "feature/pay")
    repo = AzureDevOpsRepository(client, _ref(shop))
    result = {
        "state": "SUCCEEDED",
        "new": 1,
        "new_items": [{"severity": "high", "title": "Weak check", "path": "core/Pay.java"}],
    }
    info = {"review_id": "r1", "head_sha": first_head, "pr_number": 12}
    published = await repo.publish(
        info, result, "high", "https://refactorx.example/#/r/1", Published(None, None)
    )
    status = shop.statuses[-1]
    assert status["state"] == "failed" and status["iterationId"] == 1  # the reviewed update
    assert status["context"] == {"genre": "refactorx", "name": "review"}
    assert status["targetUrl"] == "https://refactorx.example/#/r/1"
    thread = shop.threads[published.summary_id or 0]
    assert thread["status"] == 4  # closed: never blocks "resolve all comments"
    assert "<!-- refactorx:review -->" in thread["comments"][0]["content"]

    info["head_sha"] = shop.git.branches["feature/pay"]
    again = await repo.publish(info, {"state": "PARTIAL", "new": 0}, "high", None, published)
    assert again.summary_id == published.summary_id and len(shop.threads) == 1
    assert shop.threads[published.summary_id or 0]["comments"][0].get("edited")
    assert shop.statuses[-1]["state"] == "error"  # incomplete is never "succeeded"
    assert shop.statuses[-1]["iterationId"] == 2

    shop.threads.clear()  # someone deleted the thread: a new one is started
    third = await repo.publish(info, {"state": "SUCCEEDED", "new": 0}, "never", None, again)
    assert third.summary_id != again.summary_id and shop.statuses[-1]["state"] == "succeeded"

    branch = await repo.publish(
        {"review_id": "r2", "head_sha": shop.git.branches["main"], "pr_number": None},
        {"state": "SUCCEEDED", "new": 0},
        "never",
        None,
        Published(None, None),
    )
    assert branch.summary_id is None and shop.statuses[-1]["commit"] == shop.git.branches["main"]


async def test_without_permission_to_publish_the_error_is_plain(
    fake: FakeAzureDevOps, shop: AdoRepo, client: AzureDevOpsClient
) -> None:
    fake.commit(shop, "feature/pay", {"core/Pay.java": "class Pay {}\n"})
    fake.push_pull(shop, 12, "feature/pay")
    fake.allow_publish = False
    repo = AzureDevOpsRepository(client, _ref(shop))
    with pytest.raises(AzureDevOpsAccessError, match="posting the status"):
        await repo.publish(
            {"review_id": "r", "head_sha": shop.git.branches["feature/pay"], "pr_number": 12},
            {"state": "SUCCEEDED", "new": 0},
            "never",
            None,
            Published(None, None),
        )


async def test_service_hook_subscriptions_are_created_with_the_secret_and_removed(
    fake: FakeAzureDevOps, shop: AdoRepo, client: AzureDevOpsClient
) -> None:
    subscription = await client.create_subscription(
        event_type="git.pullrequest.created",
        project_id=shop.project.id,
        repository_id=shop.id,
        url="https://refactorx.example/v1/azure-devops/hooks/abc",
        secret="s" * 40,
    )
    stored = fake.subscriptions[subscription]
    assert stored["consumerInputs"]["basicAuthUsername"] == "refactorx"
    assert stored["publisherInputs"] == {"projectId": shop.project.id, "repository": shop.id}
    await client.delete_subscription(subscription)
    await client.delete_subscription(subscription)  # already gone: fine
    assert fake.subscriptions == {}
    fake.allow_hooks = False
    with pytest.raises(AzureDevOpsAccessError):
        await client.create_subscription(
            event_type="git.push",
            project_id=shop.project.id,
            repository_id=shop.id,
            url="https://refactorx.example/hook",
            secret="s" * 40,
        )


async def test_outages_are_unavailable_not_access_errors(
    fake: FakeAzureDevOps, shop: AdoRepo, client: AzureDevOpsClient
) -> None:
    fake.stop()
    with pytest.raises(AzureDevOpsUnavailableError):
        await client.repositories()
