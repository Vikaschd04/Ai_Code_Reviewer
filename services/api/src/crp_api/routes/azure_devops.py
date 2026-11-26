"""Azure DevOps connections and service hooks (P13 S1; ADR 0028).

A workspace admin connects an organisation (Services) or collection (Server) with a personal
access token or a Microsoft Entra app. The credential is tested before anything is saved: the
REST version is chosen and the readable repositories are listed. It is then stored encrypted and
never returned.

Service hooks are not signed. Each connection has its own random secret, which Azure DevOps sends
as basic authentication. A delivery is recorded once (subscription and notification id); the event
is only a hint. The review always reads the pull request or branch again through the API.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from crp_analysis.sources.azure_devops import (
    HOOK_EVENTS,
    HOOK_USER,
    Credential,
    HookEvent,
    account_name,
    credential_context,
    is_services,
    normalise_url,
    parse_event,
    verify_hook_auth,
)
from crp_analysis.sources.provider import SourceAccessError, SourceError
from crp_api.auth.dependencies import Container, CurrentPrincipal
from crp_api.auth.principal import Principal
from crp_api.errors import ApiError, ErrorResponse
from crp_api.schemas import (
    AzureDevOpsConnect,
    AzureDevOpsCredentialInput,
    AzureDevOpsHookSecret,
    AzureDevOpsStatus,
    GitInstallationResponse,
)
from crp_api.services import azure_devops as ado_service
from crp_api.services import git as git_service
from crp_core.db.models import (
    CodeReview,
    GitConnection,
    GitDelivery,
    GitInstallation,
    GitRepository,
)
from crp_core.db.session import transaction
from crp_core.domain.states import (
    CodeReviewKind,
    CodeReviewTrigger,
    GitProvider,
    MembershipRole,
)
from crp_core.secret_box import secret_box

router = APIRouter(tags=["azure-devops"], responses={401: {"model": ErrorResponse}})
_ERRORS: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorResponse},
    403: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
    503: {"model": ErrorResponse},
}
_CLAIMED = ("QUEUED", "CAPTURING", "SCANNING", "PUBLISHING", "SUCCEEDED", "PARTIAL")


def _require_admin(principal: Principal, workspace_id: uuid.UUID) -> None:
    if principal.role_in(workspace_id) is None:
        raise ApiError(404, "workspace_not_found", "Workspace not found")
    if principal.is_demo:
        raise ApiError(403, "demo_not_allowed", "The demo account cannot connect Azure DevOps")
    if not principal.has_role(workspace_id, MembershipRole.ADMIN):
        raise ApiError(
            403, "forbidden", "Only workspace admins can manage Azure DevOps connections"
        )


def _credential(body: AzureDevOpsCredentialInput) -> Credential:
    credential = Credential(
        kind=body.auth_kind.value,
        token=body.token.get_secret_value().strip() if body.token else None,
        tenant_id=body.tenant_id or None,
        client_id=body.client_id or None,
        client_secret=body.client_secret.get_secret_value() if body.client_secret else None,
    )
    try:
        credential.validate()
    except ValueError as exc:
        raise ApiError(400, "invalid_credential", str(exc)) from exc
    return credential


async def _test(container: Any, base_url: str, credential: Credential) -> tuple[str, list[Any]]:
    """Sign in, choose the REST version and list repositories, before anything is saved."""
    client = ado_service.client_for(container.settings, base_url, credential)
    try:
        version = await client.detect_api_version()
        listed = await client.repositories()
    except SourceAccessError as exc:
        raise ApiError(
            400,
            "credential_rejected",
            "Azure DevOps did not accept this sign-in, or it cannot read code. Check the token's "
            f"scopes (Code: read) or the app's access. ({exc.message})",
        ) from exc
    except SourceError as exc:
        status = 400 if exc.code == "api_version_unsupported" else 503
        raise ApiError(status, exc.code, exc.message) from exc
    finally:
        await client.close()
    return version, listed


async def _installation(
    session: AsyncSession, workspace_id: uuid.UUID, installation_id: uuid.UUID
) -> GitInstallation:
    installation = await session.get(GitInstallation, installation_id, with_for_update=True)
    if (
        installation is None
        or installation.workspace_id != workspace_id
        or installation.provider != GitProvider.AZURE_DEVOPS.value
    ):
        raise ApiError(404, "installation_not_found", "Azure DevOps connection not found")
    return installation


async def _response(
    session: AsyncSession, installation: GitInstallation
) -> GitInstallationResponse:
    await session.flush()
    repos = await git_service.repositories(session, [installation.id])
    return git_service.installation_response(installation, repos[installation.id])


@router.get("/azure-devops/status", response_model=AzureDevOpsStatus)
async def azure_devops_status(
    principal: CurrentPrincipal, container: Container
) -> AzureDevOpsStatus:
    settings = container.settings
    available = secret_box(settings) is not None
    return AzureDevOpsStatus(
        available=available,
        reason=None
        if available
        else "The operator sets CRP_SECRETS_KEY so this server can store credentials encrypted.",
        server_hosts=list(settings.azure_devops_server_hosts),
        hook_address_known=ado_service.hook_url(settings, uuid.uuid4()) is not None,
    )


@router.post(
    "/workspaces/{workspace_id}/azure-devops/connections",
    status_code=201,
    response_model=GitInstallationResponse,
    responses=_ERRORS,
)
async def connect_organisation(
    workspace_id: uuid.UUID,
    body: AzureDevOpsConnect,
    principal: CurrentPrincipal,
    container: Container,
) -> GitInstallationResponse:
    """Test a credential, then save the organisation and its repositories (admins)."""
    _require_admin(principal, workspace_id)
    settings = container.settings
    box = ado_service.box_or_error(settings)
    try:
        base_url = normalise_url(body.url, settings.azure_devops_server_hosts)
    except ValueError as exc:
        raise ApiError(400, "invalid_url", str(exc)) from exc
    credential = _credential(body)
    version, listed = await _test(container, base_url, credential)
    try:
        async with transaction(container.session_factory) as session:
            installation = GitInstallation(
                workspace_id=workspace_id,
                provider=GitProvider.AZURE_DEVOPS.value,
                account_login=account_name(base_url)[:255],
                account_type="organization" if is_services(base_url) else "collection",
                permissions={},
                base_url=base_url,
                auth_kind=credential.kind,
                credential_ciphertext=box.encrypt(
                    credential.to_json(), credential_context(workspace_id, base_url)
                ),
                credential_hint=credential.hint()[:64],
                api_version=version,
                hook_secret_ciphertext=ado_service.new_hook_secret(box, workspace_id, base_url),
                linked_by=principal.user_id,
            )
            session.add(installation)
            await session.flush()
            await ado_service.store_repositories(session, installation, listed)
            return await _response(session, installation)
    except IntegrityError as exc:
        raise ApiError(
            409, "already_connected", "This organisation is already connected to the workspace"
        ) from exc


@router.put(
    "/workspaces/{workspace_id}/azure-devops/connections/{installation_id}/credential",
    response_model=GitInstallationResponse,
    responses=_ERRORS,
)
async def replace_credential(
    workspace_id: uuid.UUID,
    installation_id: uuid.UUID,
    body: AzureDevOpsCredentialInput,
    principal: CurrentPrincipal,
    container: Container,
) -> GitInstallationResponse:
    """Replace the credential (tested first); clears "needs attention" (admins)."""
    _require_admin(principal, workspace_id)
    box = ado_service.box_or_error(container.settings)
    credential = _credential(body)
    async with transaction(container.session_factory) as session:
        base_url = (await _installation(session, workspace_id, installation_id)).base_url or ""
    version, listed = await _test(container, base_url, credential)
    async with transaction(container.session_factory) as session:
        installation = await _installation(session, workspace_id, installation_id)
        installation.auth_kind = credential.kind
        installation.credential_ciphertext = box.encrypt(
            credential.to_json(), credential_context(workspace_id, base_url)
        )
        installation.credential_hint = credential.hint()[:64]
        installation.api_version = version
        installation.attention = None
        await ado_service.store_repositories(session, installation, listed)
        return await _response(session, installation)


@router.post(
    "/workspaces/{workspace_id}/azure-devops/connections/{installation_id}/sync",
    response_model=GitInstallationResponse,
    responses=_ERRORS,
)
async def sync_organisation(
    workspace_id: uuid.UUID,
    installation_id: uuid.UUID,
    principal: CurrentPrincipal,
    container: Container,
) -> GitInstallationResponse:
    """Refresh the repository list with the saved credential (admins)."""
    _require_admin(principal, workspace_id)
    async with transaction(container.session_factory) as session:
        installation = await _installation(session, workspace_id, installation_id)
        client = ado_service.open_installation(container.settings, installation)
        try:
            listed = await client.repositories()
        except SourceAccessError as exc:
            installation.attention = (
                f"Azure DevOps stopped accepting refactorX's access ({exc.message}). "
                "Update the credential."
            )
            return await _response(session, installation)
        except SourceError as exc:
            raise ApiError(503, "azure_devops_unavailable", exc.message) from exc
        finally:
            await client.close()
        await ado_service.store_repositories(session, installation, listed)
        return await _response(session, installation)


@router.get(
    "/workspaces/{workspace_id}/azure-devops/connections/{installation_id}/hook-secret",
    response_model=AzureDevOpsHookSecret,
    responses=_ERRORS,
)
async def hook_secret(
    workspace_id: uuid.UUID,
    installation_id: uuid.UUID,
    principal: CurrentPrincipal,
    container: Container,
) -> AzureDevOpsHookSecret:
    """What to enter when service hooks are set up by hand (admins only)."""
    _require_admin(principal, workspace_id)
    async with transaction(container.session_factory) as session:
        installation = await _installation(session, workspace_id, installation_id)
        secret = ado_service.hook_secret(container.settings, installation)
    if secret is None:
        raise ApiError(409, "credential_unreadable", "The service-hook secret cannot be read")
    return AzureDevOpsHookSecret(
        url=ado_service.hook_url(container.settings, installation_id),
        username=HOOK_USER,
        password=secret,
        events=list(HOOK_EVENTS),
    )


@router.delete(
    "/workspaces/{workspace_id}/azure-devops/connections/{installation_id}",
    status_code=204,
    responses=_ERRORS,
)
async def remove_organisation(
    workspace_id: uuid.UUID,
    installation_id: uuid.UUID,
    principal: CurrentPrincipal,
    container: Container,
) -> None:
    """Remove the connection: its service hooks are deleted, its repositories disconnect, and
    reviews stay as history (admins)."""
    _require_admin(principal, workspace_id)
    async with transaction(container.session_factory) as session:
        installation = await _installation(session, workspace_id, installation_id)
        connections = list(
            (
                await session.execute(
                    select(GitConnection)
                    .join(GitRepository, GitRepository.id == GitConnection.repository_id)
                    .where(GitRepository.installation_id == installation.id)
                )
            ).scalars()
        )
        subscriptions = [s for c in connections for s in ado_service.subscriptions_of(c)]
        canceled = await git_service.request_cancel(
            session, CodeReview.connection_id.in_([c.id for c in connections])
        )
        client = ado_service.open_quietly(container.settings, installation)
        await session.delete(installation)
    await ado_service.remove_hooks(client, subscriptions)
    await git_service.cancel_reviews(container.workflows, canceled)


# -- service hooks ---------------------------------------------------------------------------------


@router.post("/azure-devops/hooks/{installation_id}", include_in_schema=False)
async def service_hook(
    installation_id: uuid.UUID, request: Request, container: Container
) -> JSONResponse:
    limit = container.settings.azure_devops_webhook_max_bytes
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise ApiError(413, "payload_too_large", "The event is too large")
    async with transaction(container.session_factory) as session:
        installation = await session.get(GitInstallation, installation_id)
        secret = (
            ado_service.hook_secret(container.settings, installation)
            if installation is not None and installation.provider == GitProvider.AZURE_DEVOPS.value
            else None
        )
    # One answer for unknown connections and wrong secrets: nothing to learn from probing.
    if secret is None or not verify_hook_auth(request.headers.get("authorization"), secret):
        raise ApiError(401, "invalid_credentials", "The service-hook credentials do not match")
    # Authenticated but unusable events (for example Azure DevOps' "Test" with sample data) are
    # answered 200: Azure DevOps puts a subscription on probation after 4xx/5xx answers.
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return JSONResponse({"outcome": "ignored", "detail": "the event is not JSON"})
    event = parse_event(payload) if isinstance(payload, dict) else None
    if event is None or not isinstance(payload, dict):
        return JSONResponse(
            {"outcome": "ignored", "detail": "no subscription or notification id in the event"}
        )
    outcome = await _handle(container, installation_id, event, payload)
    return JSONResponse(outcome, status_code=202 if outcome["outcome"] == "accepted" else 200)


async def _handle(
    container: Any, installation_id: uuid.UUID, event: HookEvent, payload: dict[str, Any]
) -> dict[str, Any]:
    to_start: list[uuid.UUID] = []
    to_cancel: list[uuid.UUID] = []
    async with transaction(container.session_factory) as session:
        row_id = (
            await session.execute(
                insert(GitDelivery)
                .values(
                    id=uuid.uuid4(),
                    provider=GitProvider.AZURE_DEVOPS.value,
                    delivery_id=event.delivery,
                    event=event.event_type,
                    action=event.pr_status,
                    outcome="received",
                )
                .on_conflict_do_nothing(
                    index_elements=[GitDelivery.provider, GitDelivery.delivery_id]
                )
                .returning(GitDelivery.id)
            )
        ).scalar_one_or_none()
        if row_id is None:
            return {"outcome": "duplicate", "detail": "this event was already received"}
        outcome, detail, to_start, to_cancel = await _code_event(
            session, installation_id, event, payload
        )
        delivery = await session.get(GitDelivery, row_id)
        if delivery is not None:
            delivery.outcome = outcome
            delivery.detail = detail
            delivery.review_ids = [str(r) for r in to_start] or None
    await git_service.cancel_reviews(container.workflows, to_cancel)
    await git_service.start_reviews(container.workflows, to_start)
    return {"outcome": outcome, "detail": detail, "reviews": [str(r) for r in to_start]}


async def _code_event(
    session: AsyncSession, installation_id: uuid.UUID, event: HookEvent, payload: dict[str, Any]
) -> tuple[str, str, list[uuid.UUID], list[uuid.UUID]]:
    installation = await session.get(GitInstallation, installation_id)
    if installation is None or installation.revoked_at is not None:
        return "ignored", "the connection is not active", [], []
    if installation.attention is not None:
        return "ignored", "the connection needs attention", [], []
    if event.repository_id is None:
        return "ignored", "no repository in the event", [], []
    repo = (
        await session.execute(
            select(GitRepository).where(
                GitRepository.installation_id == installation.id,
                GitRepository.external_key == event.repository_id,
            )
        )
    ).scalar_one_or_none()
    if repo is None or repo.removed_at is not None:
        return "ignored", "refactorX cannot read this repository", [], []
    connection = (
        await session.execute(select(GitConnection).where(GitConnection.repository_id == repo.id))
    ).scalar_one_or_none()
    if connection is None:
        return "ignored", "this repository is not connected to a project", [], []
    key = f"delivery-{event.delivery}"
    if event.event_type == "git.push":
        if f"refs/heads/{repo.default_branch}" not in event.pushed_refs:
            return "ignored", "only pushes to the default branch are reviewed", [], []
        if not connection.review_pushes:
            return "ignored", "the project does not review pushes", [], []
        review = await git_service.create_review(
            session,
            connection,
            kind=CodeReviewKind.BRANCH.value,
            trigger=CodeReviewTrigger.PUSH.value,
            key=key,
            ref=repo.default_branch,
            delivery_id=event.delivery,
        )
        return "accepted", "default branch review queued", [review], []
    if event.event_type not in {"git.pullrequest.created", "git.pullrequest.updated"}:
        return "ignored", f"{event.event_type} events are not used", [], []
    if event.pr_number is None:
        return "ignored", "no pull request number", [], []
    if event.pr_status in {"completed", "abandoned"}:
        canceled = await git_service.request_cancel(
            session,
            CodeReview.project_id == connection.project_id,
            CodeReview.kind == CodeReviewKind.PULL_REQUEST.value,
            CodeReview.pr_number == event.pr_number,
        )
        return "accepted", "pull request closed; its reviews stop", [], canceled
    if not connection.review_pull_requests:
        return "ignored", "the project does not review pull requests", [], []
    if (payload.get("resource") or {}).get("forkSource") and not connection.review_forks:
        return (
            "ignored",
            "pull requests from forks are reviewed only when a project admin allows it",
            [],
            [],
        )
    # "Updated" also fires for votes, reviewers and descriptions. The event's commit is only a
    # hint, used to skip the events that cannot change the reviewed code; the review itself
    # reads the pull request again.
    hint = ((payload.get("resource") or {}).get("lastMergeSourceCommit") or {}).get("commitId")
    if event.event_type == "git.pullrequest.updated" and isinstance(hint, str):
        seen = await session.scalar(
            select(CodeReview.id)
            .where(
                CodeReview.project_id == connection.project_id,
                CodeReview.kind == CodeReviewKind.PULL_REQUEST.value,
                CodeReview.pr_number == event.pr_number,
                CodeReview.head_sha == hint,
                CodeReview.state.in_(_CLAIMED),
            )
            .limit(1)
        )
        if seen is not None:
            return "ignored", "this commit of the pull request is already reviewed", [], []
    review = await git_service.create_review(
        session,
        connection,
        kind=CodeReviewKind.PULL_REQUEST.value,
        trigger=CodeReviewTrigger.PULL_REQUEST.value,
        key=key,
        pr_number=event.pr_number,
        delivery_id=event.delivery,
    )
    return "accepted", "pull request review queued", [review], []
