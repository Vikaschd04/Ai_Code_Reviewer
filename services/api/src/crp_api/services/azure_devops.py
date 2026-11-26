"""Azure DevOps connection helpers for routes (P13 S1; ADR 0028).

Credentials and the service-hook secret are stored only encrypted (``SecretBox``), bound to the
workspace and organisation URL, and decrypted only for the request that needs them.
"""

from __future__ import annotations

import logging
import secrets
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from crp_analysis.sources.azure_devops import (
    HOOK_EVENTS,
    AzureDevOpsClient,
    Credential,
    credential_context,
    hook_secret_context,
)
from crp_analysis.sources.provider import SourceAccessError, SourceError
from crp_api.errors import ApiError
from crp_core.config import Settings
from crp_core.db.models import GitConnection, GitInstallation, GitRepository
from crp_core.db.session import transaction
from crp_core.domain.states import GitProvider
from crp_core.secret_box import SecretBox, SecretBoxError, secret_box

logger = logging.getLogger(__name__)

HOOK_PATH = "/v1/azure-devops/hooks/{installation_id}"


def box_or_error(settings: Settings) -> SecretBox:
    box = secret_box(settings)
    if box is None:
        raise ApiError(
            503,
            "secrets_unavailable",
            "This server cannot store credentials: the operator sets CRP_SECRETS_KEY first",
        )
    return box


def client_for(
    settings: Settings, base_url: str, credential: Credential, api_version: str | None = None
) -> AzureDevOpsClient:
    return AzureDevOpsClient(
        base_url,
        credential,
        api_version=api_version,
        authority_url=settings.azure_devops_authority_url,
        timeout=settings.azure_devops_request_timeout_seconds,
    )


def open_installation(settings: Settings, installation: GitInstallation) -> AzureDevOpsClient:
    """A client with the installation's stored credential (decrypted here, never returned)."""
    box = box_or_error(settings)
    try:
        plain = box.decrypt(
            installation.credential_ciphertext or "",
            credential_context(installation.workspace_id, installation.base_url or ""),
        )
    except SecretBoxError as exc:
        raise ApiError(
            409,
            "credential_unreadable",
            "The saved credential cannot be read (the server's secret changed); enter it again",
        ) from exc
    return client_for(
        settings, installation.base_url or "", Credential.from_json(plain), installation.api_version
    )


def hook_secret(settings: Settings, installation: GitInstallation) -> str | None:
    box = secret_box(settings)
    if box is None or not installation.hook_secret_ciphertext:
        return None
    try:
        return box.decrypt(
            installation.hook_secret_ciphertext,
            hook_secret_context(installation.workspace_id, installation.base_url or ""),
        )
    except SecretBoxError:
        return None


def new_hook_secret(box: SecretBox, workspace_id: uuid.UUID, base_url: str) -> str:
    return box.encrypt(secrets.token_urlsafe(32), hook_secret_context(workspace_id, base_url))


def hook_url(settings: Settings, installation_id: uuid.UUID) -> str | None:
    """Where Azure DevOps sends events: the API's public address (or the one web origin that
    serves the API), or None when this server does not know its public address."""
    base = settings.public_api_url or (
        settings.allowed_web_origins[0] if settings.allowed_web_origins else None
    )
    if not base:
        return None
    return base.rstrip("/") + HOOK_PATH.format(installation_id=installation_id)


async def store_repositories(
    session: AsyncSession, installation: GitInstallation, listed: list[dict[str, Any]]
) -> None:
    """Upsert the repositories the credential can read; mark missing ones removed."""
    now = datetime.now(UTC)
    existing = {
        r.external_key: r
        for r in (
            await session.execute(
                select(GitRepository).where(GitRepository.installation_id == installation.id)
            )
        ).scalars()
    }
    seen: set[str] = set()
    for item in listed:
        if item.get("isDisabled"):
            continue
        key = str(item["id"])[:64]
        project = item.get("project") or {}
        full_name = f"{project.get('name', '')}/{item.get('name', '')}"[:255]
        branch = str(item.get("defaultBranch") or "refs/heads/main")
        branch = branch.removeprefix("refs/heads/")[:255]
        seen.add(key)
        repo = existing.get(key)
        if repo is None:
            session.add(
                GitRepository(
                    workspace_id=installation.workspace_id,
                    installation_id=installation.id,
                    external_key=key,
                    scope_key=str(project.get("id", ""))[:64],
                    full_name=full_name,
                    default_branch=branch,
                    private=True,
                    archived=False,
                )
            )
        else:
            repo.full_name = full_name
            repo.default_branch = branch
            repo.scope_key = str(project.get("id") or repo.scope_key or "")[:64]
            repo.removed_at = None
    for external, repo in existing.items():
        if external not in seen and repo.removed_at is None:
            repo.removed_at = now
    installation.synced_at = now


async def ensure_hooks(container: Any, connection_id: uuid.UUID) -> dict[str, object] | None:
    """Create the service-hook subscriptions for a connected Azure DevOps repository.

    Without permission to create them, the connection records the manual steps instead. Nothing
    here fails the caller: the outcome is stored on the connection and returned.
    """
    settings: Settings = container.settings
    async with transaction(container.session_factory) as session:
        row = (
            await session.execute(
                select(GitConnection, GitRepository, GitInstallation)
                .join(GitRepository, GitRepository.id == GitConnection.repository_id)
                .join(GitInstallation, GitInstallation.id == GitRepository.installation_id)
                .where(GitConnection.id == connection_id)
            )
        ).one_or_none()
        if row is None or row[2].provider != GitProvider.AZURE_DEVOPS.value:
            return None
        connection, repository, installation = row
        existing = subscriptions_of(connection)
        secret = hook_secret(settings, installation)
        url = hook_url(settings, installation.id)
    hooks: dict[str, object]
    if existing:
        hooks = dict(connection.hooks or {})
    elif secret is None or url is None:
        hooks = {
            "state": "manual",
            "subscriptions": [],
            "reason": "This server does not know its public address (CRP_PUBLIC_API_URL), so "
            "Azure DevOps cannot be told where to send changes.",
        }
    else:
        created: list[str] = []
        try:
            client = open_installation(settings, installation)
        except ApiError as exc:
            hooks = {"state": "manual", "subscriptions": [], "reason": exc.message}
        else:
            try:
                for event in HOOK_EVENTS:
                    created.append(
                        await client.create_subscription(
                            event_type=event,
                            project_id=repository.scope_key or "",
                            repository_id=repository.external_key or "",
                            url=url,
                            secret=secret,
                        )
                    )
                hooks = {"state": "ready", "subscriptions": created, "reason": None}
            except SourceError as exc:
                for subscription in created:  # all or nothing
                    try:
                        await client.delete_subscription(subscription)
                    except SourceError:
                        logger.warning("could not remove a partial service hook")
                reason = (
                    "The credential may not create service hooks in this project."
                    if isinstance(exc, SourceAccessError)
                    else f"Azure DevOps did not create the service hooks ({exc.message})."
                )
                hooks = {"state": "manual", "subscriptions": [], "reason": reason}
            finally:
                await client.close()
    async with transaction(container.session_factory) as session:
        # Core UPDATE: bookkeeping must not bump the policy version admins edit against.
        await session.execute(
            update(GitConnection).where(GitConnection.id == connection_id).values(hooks=hooks)
        )
    return hooks


def open_quietly(settings: Settings, installation: GitInstallation) -> AzureDevOpsClient | None:
    """A client for cleaning up, or None when the stored credential cannot be used."""
    try:
        return open_installation(settings, installation)
    except ApiError:
        logger.warning("could not open the Azure DevOps connection to remove service hooks")
        return None


def subscriptions_of(connection: GitConnection) -> list[str]:
    listed = (connection.hooks or {}).get("subscriptions")
    return [str(x) for x in listed] if isinstance(listed, list) else []


async def remove_hooks(client: AzureDevOpsClient | None, subscriptions: list[str]) -> None:
    """Delete service-hook subscriptions refactorX created (best effort; logged on failure)."""
    if client is None:
        return
    try:
        for subscription in subscriptions:
            try:
                await client.delete_subscription(subscription)
            except SourceError:
                logger.warning("could not remove a service hook")
    finally:
        await client.close()
