"""Azure DevOps connections (P13 S1; ADR 0028): an installation can be an Azure DevOps
organisation or Server collection with an encrypted credential and service-hook secret;
repositories are identified by GUIDs (repository and project); connections remember their
service-hook subscriptions; sources and intakes accept the mode ``azure_devops``.

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-26 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MODES_BEFORE = (
    "mode IN ('zip_upload', 'local_runner', 'browser_files', 'registered_mount', 'github')"
)
_MODES_AFTER = (
    "mode IN ('zip_upload', 'local_runner', 'browser_files', 'registered_mount', 'github', "
    "'azure_devops')"
)
_PROVIDERS_BEFORE = "provider IN ('github')"
_PROVIDERS_AFTER = "provider IN ('github', 'azure_devops')"
_PROVIDER_FIELDS = (
    "(provider = 'github' AND external_id IS NOT NULL) OR (provider = 'azure_devops' "
    "AND base_url IS NOT NULL AND auth_kind IS NOT NULL "
    "AND credential_ciphertext LIKE 'v1.%' AND hook_secret_ciphertext LIKE 'v1.%')"
)


def _replace(table: str, name: str, check: str) -> None:
    op.drop_constraint(op.f(f"ck_{table}_{name}"), table, type_="check")
    op.create_check_constraint(op.f(f"ck_{table}_{name}"), table, check)


def upgrade() -> None:
    for table in ("sources", "intakes"):
        _replace(table, "mode_valid", _MODES_AFTER)
    for table in ("git_installations", "git_deliveries"):
        _replace(table, "provider_valid", _PROVIDERS_AFTER)

    op.alter_column(
        "git_installations", "external_id", existing_type=sa.BigInteger(), nullable=True
    )
    op.add_column("git_installations", sa.Column("base_url", sa.String(length=500), nullable=True))
    op.add_column("git_installations", sa.Column("auth_kind", sa.String(length=24), nullable=True))
    op.add_column("git_installations", sa.Column("credential_ciphertext", sa.Text(), nullable=True))
    op.add_column(
        "git_installations", sa.Column("credential_hint", sa.String(length=64), nullable=True)
    )
    op.add_column("git_installations", sa.Column("api_version", sa.String(length=8), nullable=True))
    op.add_column(
        "git_installations", sa.Column("hook_secret_ciphertext", sa.Text(), nullable=True)
    )
    op.add_column("git_installations", sa.Column("attention", sa.Text(), nullable=True))
    op.create_unique_constraint(
        op.f("uq_git_installations_workspace_id_base_url"),
        "git_installations",
        ["workspace_id", "base_url"],
    )
    op.create_check_constraint(
        op.f("ck_git_installations_auth_kind_valid"),
        "git_installations",
        "auth_kind IS NULL OR auth_kind IN ('pat', 'service_principal')",
    )
    op.create_check_constraint(
        op.f("ck_git_installations_provider_fields"), "git_installations", _PROVIDER_FIELDS
    )

    op.alter_column("git_repositories", "external_id", existing_type=sa.BigInteger(), nullable=True)
    op.add_column(
        "git_repositories", sa.Column("external_key", sa.String(length=64), nullable=True)
    )
    op.add_column("git_repositories", sa.Column("scope_key", sa.String(length=64), nullable=True))
    op.create_unique_constraint(
        op.f("uq_git_repositories_installation_id_external_key"),
        "git_repositories",
        ["installation_id", "external_key"],
    )
    op.create_check_constraint(
        op.f("ck_git_repositories_external_identity"),
        "git_repositories",
        "external_id IS NOT NULL OR (external_key IS NOT NULL AND scope_key IS NOT NULL)",
    )

    op.add_column(
        "git_connections",
        sa.Column(
            "hooks",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    # Azure DevOps rows cannot be represented before this revision: remove them first.
    op.execute(
        "DELETE FROM git_installations WHERE provider = 'azure_devops'"  # cascades to repositories
    )
    op.execute("DELETE FROM git_deliveries WHERE provider = 'azure_devops'")
    op.execute(
        "UPDATE sources SET mode = 'github' WHERE mode = 'azure_devops'"
    )  # kept as history; the connection is gone
    op.execute("UPDATE intakes SET mode = 'github' WHERE mode = 'azure_devops'")

    op.drop_column("git_connections", "hooks")

    op.drop_constraint(
        op.f("ck_git_repositories_external_identity"), "git_repositories", type_="check"
    )
    op.drop_constraint(
        op.f("uq_git_repositories_installation_id_external_key"), "git_repositories", type_="unique"
    )
    op.drop_column("git_repositories", "scope_key")
    op.drop_column("git_repositories", "external_key")
    op.alter_column(
        "git_repositories", "external_id", existing_type=sa.BigInteger(), nullable=False
    )

    op.drop_constraint(
        op.f("ck_git_installations_provider_fields"), "git_installations", type_="check"
    )
    op.drop_constraint(
        op.f("ck_git_installations_auth_kind_valid"), "git_installations", type_="check"
    )
    op.drop_constraint(
        op.f("uq_git_installations_workspace_id_base_url"), "git_installations", type_="unique"
    )
    for column in (
        "attention",
        "hook_secret_ciphertext",
        "api_version",
        "credential_hint",
        "credential_ciphertext",
        "auth_kind",
        "base_url",
    ):
        op.drop_column("git_installations", column)
    op.alter_column(
        "git_installations", "external_id", existing_type=sa.BigInteger(), nullable=False
    )

    for table in ("git_installations", "git_deliveries"):
        _replace(table, "provider_valid", _PROVIDERS_BEFORE)
    for table in ("sources", "intakes"):
        _replace(table, "mode_valid", _MODES_BEFORE)
