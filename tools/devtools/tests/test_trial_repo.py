"""``crp-dev trial-repo`` (docs/SANDBOX_TRIAL.md): a synthetic two-branch repository whose pull
request shows new problems and SAP Commerce changes."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from crp_analysis.frameworks import registry
from crp_analysis.frameworks.sap_model import build_model, diff_models
from crp_devtools.infra import InfraError
from crp_devtools.trial_repo import BRANCH, ORDERS, create_trial_repo

GIT = shutil.which("git") or "git"


def _git(folder: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603 - fixed git reads on the test's own folder
        [GIT, *args], cwd=folder, capture_output=True, text=True, check=True
    ).stdout


def _texts(folder: Path, ref: str) -> dict[str, str]:
    files = _git(folder, "ls-tree", "-r", "--name-only", ref).split()
    detection = registry.detect(set(files))
    return {f: _git(folder, "show", f"{ref}:{f}") for f in files if registry.wants(f, detection)}


def test_the_trial_repository_has_a_pull_request_with_sap_changes(tmp_path: Path) -> None:
    folder = create_trial_repo(tmp_path / "trial")
    assert _git(folder, "branch", "--show-current").strip() == "main"
    assert set(_git(folder, "branch", "--format=%(refname:short)").split()) == {"main", BRANCH}
    assert _git(folder, "status", "--porcelain") == ""  # everything committed
    changed = set(_git(folder, "diff", "--name-only", "main", BRANCH).split())
    assert ORDERS in changed and len(changed) == 4
    labels = {
        c.label
        for c in diff_models(
            build_model(_texts(folder, "main")), build_model(_texts(folder, BRANCH))
        )
    }
    assert labels == {
        "Item attribute Order.deliveryInstructions removed",
        "Process transition order-process:checkFraud:OK now goes to waitForErp",
        "Configuration property shop.fraud.threshold: value changed",
    }
    assert 'status == "CANCELLED"' in _git(folder, "show", f"{BRANCH}:{ORDERS}")
    with pytest.raises(InfraError, match="already exists"):
        create_trial_repo(folder)
