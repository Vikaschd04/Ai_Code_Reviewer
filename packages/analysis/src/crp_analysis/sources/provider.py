"""The source provider interface the review pipeline uses (P13; ADR 0028).

A ``RepositoryClient`` is bound to one repository of one connection. GitHub
(``crp_analysis.sources.github``) and Azure DevOps (``crp_analysis.sources.azure_devops``)
implement it; their differences stay inside the implementations, while the review pipeline,
policies, publication text and audit are shared.

Errors are provider-neutral, so the pipeline can tell "try again later" from "access was
withdrawn" from "not found" without knowing which provider answered.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import IO, Any, Literal, Protocol


class SourceError(Exception):
    """A provider call failed; ``code`` is stable, ``message`` is plain text for people."""

    def __init__(self, code: str, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


class SourceUnavailableError(SourceError):
    """The provider could not be reached, was rate limited or failed (retry later)."""


class SourceAccessError(SourceError):
    """The provider refused the credentials or the access (the connection needs attention)."""


class SourceNotFoundError(SourceError):
    """The repository, branch, pull request or commit does not exist (any more)."""


class SourceConflictError(SourceError):
    """The provider refused a change (for example, a branch that already exists)."""


@dataclass(frozen=True, slots=True)
class TreeEntry:
    path: str
    mode: str  # 100644, 100755, 120000 (symlink), 160000 (submodule), 040000 (tree)
    kind: str  # blob, tree, commit
    sha: str
    size: int | None


@dataclass(frozen=True, slots=True)
class PullRequest:
    """A pull request as the review pipeline needs it, whatever the provider."""

    number: int
    state: str  # open, closed, merged
    title: str
    author: str | None
    url: str
    head_sha: str
    head_ref: str
    base_sha: str
    base_ref: str
    fork: bool
    draft: bool


@dataclass(frozen=True, slots=True)
class Published:
    """What a publication left on the provider: the status or check id, the summary's id."""

    status_id: int | None
    summary_id: int | None


ArchiveRoot = Literal["always", "detect"]


class RepositoryClient(Protocol):
    """One repository of one connection; every call reads or writes only that repository."""

    @property
    def provider(self) -> str: ...  # GitProvider value

    @property
    def label(self) -> str: ...  # "GitHub", "Azure DevOps": for plain messages

    @property
    def full_name(self) -> str: ...

    @property
    def archive_root(self) -> ArchiveRoot:
        """Whether the provider's commit archive wraps the files in one top-level folder
        ("always"), or that is decided by comparing the archive with the commit's tree."""
        ...

    async def branch_head(self, branch: str) -> str: ...

    async def pull_request(self, number: int) -> PullRequest: ...

    async def merge_base(self, base: str, head: str) -> str: ...

    async def download_archive(self, sha: str, sink: IO[bytes], *, max_bytes: int) -> int: ...

    async def commit_tree(self, sha: str) -> str: ...

    async def tree(self, tree_sha: str) -> tuple[list[TreeEntry], bool]: ...

    async def blob(self, sha: str, *, max_bytes: int) -> bytes: ...

    async def publish(
        self,
        info: dict[str, Any],
        result: dict[str, Any],
        threshold: str,
        link: str | None,
        previous: Published,
    ) -> Published:
        """Post the review's status (or check) and, for a pull request, its summary comment,
        updating refactorX's earlier summary in place when it still exists."""
        ...
