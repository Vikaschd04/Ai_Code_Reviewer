"""Azure DevOps reviews (P13 S1; ADR 0028) on the real stack against the labelled fake Azure DevOps.

The API, worker, Temporal, PostgreSQL and every analyzer are real. Only Azure DevOps is the test
double in ``crp_devtools.testing.fake_azure_devops``. Covered:
- connecting an organisation and a repository (service hooks created);
- the first review of the default branch, captured exactly as committed without Git;
- a pull request reviewed against its merge base;
- the status posted on the reviewed update and the summary thread edited in place;
- an archive wrapped in a folder;
- a revoked credential that stops later reviews until an admin replaces it;
- the SAP Commerce change model (P13 S2) on a pull request, in the review and its summary.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import secrets
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from crp_core.config import Settings
from crp_devtools.testing.fake_azure_devops import AdoRepo, FakeAzureDevOps

pytestmark = pytest.mark.integration
REPO_ROOT = Path(__file__).resolve().parents[3]

StackFactory = Callable[..., contextlib.AbstractAsyncContextManager[Any]]
TERMINAL = {"SUCCEEDED", "PARTIAL", "FAILED", "SUPERSEDED", "SKIPPED", "CANCELED"}
ORDERS = (
    "package shop;\n\npublic class Orders {\n    public boolean paid(String status) {\n"
    '        return status == "PAID";\n    }\n}\n'
)
ORDERS_MORE = ORDERS.replace(
    "}\n}\n",
    '}\n\n    public boolean bulk(String kind) {\n        return kind == "BULK";\n    }\n}\n',
)
FILES: dict[str, Any] = {
    "README.md": "# Shop\n",
    "core/src/shop/Orders.java": ORDERS,
    "core/resources/core-items.xml": "<items/>\n",
}


@dataclass
class World:
    fake: FakeAzureDevOps
    repo: AdoRepo
    settings: Settings
    main: str


@pytest.fixture
def world(settings: Settings) -> Iterator[World]:
    fake = FakeAzureDevOps().start()
    repo = fake.add_repo(fake.add_project("Commerce"), "shop")
    main = fake.commit(repo, "main", FILES, message="initial")
    configured = settings.model_copy(
        update={
            "secrets_key": SecretStr("s" * 48),
            "azure_devops_server_hosts": ("127.0.0.1",),
            "azure_devops_authority_url": fake.authority_url,
        }
    )
    try:
        yield World(fake, repo, configured, main)
    finally:
        fake.stop()


async def wait_review(stack: Any, review_id: str, limit: float = 240) -> dict[str, Any]:
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        review = await stack.ok("GET", f"/v1/code-reviews/{review_id}")
        if review["state"] in TERMINAL:
            return dict(review)
        await asyncio.sleep(0.3)
    raise AssertionError(f"review {review_id} did not finish")


async def connect(stack: Any, world: World) -> tuple[str, str, dict[str, Any]]:
    organisation = await stack.ok(
        "POST",
        f"/v1/workspaces/{stack.workspace_id}/azure-devops/connections",
        json={"url": world.fake.base_url, "auth_kind": "pat", "token": world.fake.pat},
    )
    repository = organisation["repositories"][0]
    project = await stack.project(f"Shop {secrets.token_hex(3)}")
    connection = await stack.ok(
        "PUT", f"/v1/projects/{project}/git-connection", json={"repository_id": repository["id"]}
    )
    assert connection["status"] == "active" and connection["hooks"]["state"] == "ready"
    first = (await stack.ok("GET", f"/v1/projects/{project}/code-reviews"))["items"]
    assert len(first) == 1
    return project, organisation["id"], await wait_review(stack, first[0]["id"])


async def event(
    stack: Any, world: World, installation: str, event_type: str, number: int | None = None
) -> httpx.Response:
    """Deliver the event Azure DevOps would send for the subscription refactorX created."""
    subscription = next(
        s for s in world.fake.subscriptions.values() if s["eventType"] == event_type
    )
    payload = world.fake.event_payload(subscription["id"], event_type, world.repo, number)
    secret = subscription["consumerInputs"]["basicAuthPassword"]
    token = base64.b64encode(f"refactorx:{secret}".encode()).decode()
    url = f"{stack.server.url}/v1/azure-devops/hooks/{installation}"
    async with httpx.AsyncClient() as client:
        return await client.post(
            url, json=payload, headers={"Authorization": f"Basic {token}"}, timeout=30
        )


async def test_a_pull_request_is_reviewed_and_reported_on_azure_devops(
    world: World, stack_factory: StackFactory
) -> None:
    async with stack_factory(world.settings) as stack:
        project, installation, first = await connect(stack, world)
        assert first["state"] == "SUCCEEDED", first
        assert first["head_sha"] == world.main and first["repository"] == "Commerce/shop"
        assert first["provider"] == "azure_devops" and first["publish_state"] == "off"
        snapshot = await stack.ok("GET", f"/v1/snapshots/{first['head_snapshot_id']}")
        assert snapshot["source_mode"] == "azure_devops" and snapshot["git_commit"] == world.main
        assert snapshot["git_tree_sha"] == world.repo.git.commits[world.main].tree
        files = (await stack.ok("GET", f"/v1/snapshots/{snapshot['id']}/files?limit=50"))["items"]
        assert {f["path"] for f in files} == set(FILES)

        connection = await stack.ok("GET", f"/v1/projects/{project}/git-connection")
        await stack.ok(
            "PATCH",
            f"/v1/projects/{project}/git-connection",
            json={"version": connection["version"], "publish_checks": True},
        )
        world.fake.commit(world.repo, "feature/bulk", {"core/src/shop/Orders.java": ORDERS_MORE})
        world.fake.push_pull(world.repo, 12, "feature/bulk", "Bulk orders")
        accepted = await event(stack, world, installation, "git.pullrequest.created", 12)
        assert accepted.status_code == 202, accepted.text
        review = await wait_review(stack, accepted.json()["reviews"][0])
        assert review["state"] == "SUCCEEDED", review
        assert review["kind"] == "pull_request" and review["pr_number"] == 12
        assert review["merge_base_sha"] == world.main
        assert review["pr_title"] == "Bulk orders"
        assert review["pr_url"] == f"{world.fake.base_url}/Commerce/_git/shop/pullrequest/12"
        assert {(i["path"], i["line"]) for i in review["result"]["new_items"]} == {
            ("core/src/shop/Orders.java", 9)
        }
        assert review["publish_state"] == "published", review
        status = world.repo.statuses[-1]
        assert status["pull"] == 12 and status["iterationId"] == 1
        assert status["state"] == "succeeded"  # report only: no threshold set
        assert status["description"].startswith("2 new problems in this pull request")
        threads = list(world.repo.threads.values())
        assert (
            len(threads) == 1
            and "<!-- refactorx:review -->" in threads[0]["comments"][0]["content"]
        )

        world.fake.commit(world.repo, "feature/bulk", {"README.md": "# Shop\n\nBulk.\n"})
        world.fake.push_pull(world.repo, 12, "feature/bulk")
        updated = await event(stack, world, installation, "git.pullrequest.updated", 12)
        second = await wait_review(stack, updated.json()["reviews"][0])
        assert second["state"] == "SUCCEEDED" and second["publish_state"] == "published"
        assert world.repo.statuses[-1]["iterationId"] == 2
        assert len(world.repo.threads) == 1  # the summary was edited in place
        assert threads[0]["comments"][0].get("edited")


async def test_a_wrapped_archive_and_a_revoked_credential(
    world: World, stack_factory: StackFactory
) -> None:
    world.fake.archive_folder = "shop"  # one extra top-level folder, decided against the tree
    async with stack_factory(world.settings) as stack:
        project, installation, first = await connect(stack, world)
        assert first["state"] == "SUCCEEDED", first
        snapshot = await stack.ok("GET", f"/v1/snapshots/{first['head_snapshot_id']}")
        files = (await stack.ok("GET", f"/v1/snapshots/{snapshot['id']}/files?limit=50"))["items"]
        assert {f["path"] for f in files} == set(FILES)

        world.fake.revoke()
        started = await stack.ok(
            "POST", f"/v1/projects/{project}/code-reviews", json={"kind": "branch"}
        )
        failed = await wait_review(stack, started["id"])
        assert failed["state"] == "FAILED" and failed["error_code"] == "azure_devops_access_denied"
        connection = await stack.ok("GET", f"/v1/projects/{project}/git-connection")
        assert connection["status"] == "needs_attention"
        refused = await stack.client.post(
            f"/v1/projects/{project}/code-reviews", json={"kind": "branch"}
        )
        assert refused.status_code == 409 and refused.json()["code"] == "needs_attention"

        await stack.ok(
            "PUT",
            f"/v1/workspaces/{stack.workspace_id}/azure-devops/connections/{installation}"
            "/credential",
            json={"auth_kind": "pat", "token": world.fake.pat},
        )
        world.fake.commit(world.repo, "main", {"README.md": "# Shop v2\n"})
        pushed = await event(stack, world, installation, "git.push")
        assert pushed.status_code == 202, pushed.text
        again = await wait_review(stack, pushed.json()["reviews"][0])
        assert (
            again["state"] == "SUCCEEDED" and again["head_sha"] == world.repo.git.branches["main"]
        )


SAP_FIXTURE = REPO_ROOT / "fixtures" / "projects" / "sap-commerce-flows"
SAP_ITEMS = "core-customize/hybris/bin/custom/shopcore/resources/shopcore-items.xml"
SAP_PROCESS = (
    "core-customize/hybris/bin/custom/shopcore/resources/shopcore/processes/order-process.xml"
)


@pytest.fixture
def sap_world(settings: Settings) -> Iterator[World]:
    fake = FakeAzureDevOps().start()
    repo = fake.add_repo(fake.add_project("Commerce"), "shop")
    files: dict[str, Any] = {
        p.relative_to(SAP_FIXTURE).as_posix(): p.read_text()
        for p in sorted(SAP_FIXTURE.rglob("*"))
        if p.is_file()
    }
    main = fake.commit(repo, "main", files, message="initial")
    configured = settings.model_copy(
        update={
            "secrets_key": SecretStr("s" * 48),
            "azure_devops_server_hosts": ("127.0.0.1",),
            "azure_devops_authority_url": fake.authority_url,
        }
    )
    try:
        yield World(fake, repo, configured, main)
    finally:
        fake.stop()


async def test_a_pull_request_reports_its_sap_commerce_changes(
    sap_world: World, stack_factory: StackFactory
) -> None:
    world = sap_world
    async with stack_factory(world.settings) as stack:
        project, installation, first = await connect(stack, world)
        assert first["state"] == "SUCCEEDED", first
        assert first["result"]["sap_changes"] is None  # nothing to compare the first review with
        connection = await stack.ok("GET", f"/v1/projects/{project}/git-connection")
        await stack.ok(
            "PATCH",
            f"/v1/projects/{project}/git-connection",
            json={"version": connection["version"], "publish_checks": True},
        )
        files = world.repo.git.commits[world.main].files
        items = files[SAP_ITEMS].data.decode()  # type: ignore[union-attr]
        process = files[SAP_PROCESS].data.decode()  # type: ignore[union-attr]
        removed = (
            '        <attribute qualifier="deliveryInstructions" type="java.lang.String">\n'
            '          <persistence type="property"/>\n        </attribute>\n'
        )
        assert removed in items
        world.fake.commit(
            world.repo,
            "feature/erp",
            {
                SAP_ITEMS: items.replace(removed, ""),
                SAP_PROCESS: process.replace(
                    '<transition name="OK" to="sendOrderToErp"/>',
                    '<transition name="OK" to="waitForErp"/>',
                ),
            },
        )
        world.fake.push_pull(world.repo, 21, "feature/erp", "Skip the ERP send")
        accepted = await event(stack, world, installation, "git.pullrequest.created", 21)
        review = await wait_review(stack, accepted.json()["reviews"][0])
        assert review["state"] in {"SUCCEEDED", "PARTIAL"}, review
        sap = review["changes"]["sap"]
        assert [item["label"] for item in sap["items"]] == [
            "Item attribute Order.deliveryInstructions removed",
            "Process transition order-process:checkFraud:OK now goes to waitForErp",
        ]
        assert sap["items"][0]["path"] == SAP_ITEMS and sap["items"][0]["line"] == 18
        assert review["result"]["sap_changes"]["count"] == 2
        impact = review["changes"]["impact"]  # P13 S3a
        assert {(f["kind"], f["name"], f["risk"], f["confidence"]) for f in impact["flows"]} == {
            ("Business process", "order-process", "high", "direct"),
            ("Integration", "ShopErpOrder", "high", "direct"),
        }
        assert review["result"]["impact"]["counts"] == {"high": 2, "medium": 0, "low": 0}
        assert review["publish_state"] == "published"
        summary = next(iter(world.repo.threads.values()))["comments"][0]["content"]
        assert (
            "SAP Commerce changes (2): Type system: 1 removed; Business processes: 1 changed."
            in summary
        )
        assert "- Item attribute Order.deliveryInstructions removed" in summary
        assert "Business impact (provisional weights): 2 high." in summary
        assert "- High: Integration ShopErpOrder (through SAP configuration)" in summary
