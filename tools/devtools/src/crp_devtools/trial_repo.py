"""``crp-dev trial-repo``: a synthetic SAP Commerce repository for a trial in your own test
Azure DevOps organisation or GitHub account, before the pilot (docs/SANDBOX_TRIAL.md).

The repository has two branches:
- ``main``: the labelled ``sap-commerce-flows`` fixture plus a small, clean Java class;
- ``trial/erp-change``: one commit whose pull request into ``main`` shows every result of a
  review:
  - two new problems (string comparison with ``==``);
  - SAP Commerce changes: an item attribute removed and an order-process transition rerouted;
  - a changed configuration value.

No customer code and no secrets are written. Git runs only on this new folder: ``init``, ``add``
and ``commit`` with a fixed identity; hooks are switched off.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from crp_devtools.infra import InfraError
from crp_devtools.testing.fixture_projects import fixtures_root

BRANCH = "trial/erp-change"
ORDERS = "core-customize/hybris/bin/custom/shopcore/src/com/shop/core/checkout/OrderStatus.java"
ITEMS = "core-customize/hybris/bin/custom/shopcore/resources/shopcore-items.xml"
PROCESS = "core-customize/hybris/bin/custom/shopcore/resources/shopcore/processes/order-process.xml"
PROJECT = "core-customize/hybris/bin/custom/shopcore/project.properties"

_ORDERS_MAIN = """package com.shop.core.checkout;

/** Synthetic trial class (refactorX trial repository). */
public class OrderStatus {
    public boolean paid(final String status) {
        return "PAID".equals(status);
    }
}
"""
_ORDERS_CHANGE = """package com.shop.core.checkout;

/** Synthetic trial class (refactorX trial repository). */
public class OrderStatus {
    public boolean paid(final String status) {
        return "PAID".equals(status);
    }

    public boolean cancelled(final String status) {
        return status == "CANCELLED";
    }
}
"""
_README = """# refactorX trial repository (synthetic)

Synthetic SAP Commerce layout for trying refactorX with your own test Azure DevOps organisation or
GitHub account before a pilot. It contains no SAP code and no real data. Created by
`uv run crp-dev trial-repo`; see docs/SANDBOX_TRIAL.md in the refactorX repository.

- `main`: the starting point refactorX reviews when the repository is connected.
- `trial/erp-change`: open a pull request from this branch into `main`. Expected review:
  - 2 new problems in `OrderStatus.java` (strings compared with `==`);
  - SAP Commerce changes: item attribute `Order.deliveryInstructions` removed, process transition
    `order-process:checkFraud:OK` rerouted to `waitForErp`, configuration `shop.fraud.threshold`
    value changed.
"""
_REMOVED_ATTRIBUTE = (
    '        <attribute qualifier="deliveryInstructions" type="java.lang.String">\n'
    '          <persistence type="property"/>\n'
    "        </attribute>\n"
)


def _git(folder: Path, *args: str) -> None:
    command = [
        "git",
        "-c",
        "user.name=refactorX trial",
        "-c",
        "user.email=trial@example.invalid",
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "commit.gpgsign=false",
        *args,
    ]
    result = subprocess.run(  # noqa: S603 - fixed git arguments on a folder this command created
        command, cwd=folder, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise InfraError(f"git {args[0]} failed: {result.stderr.strip()[:300]}")


def _replace(folder: Path, path: str, old: str, new: str) -> None:
    target = folder / path
    text = target.read_text(encoding="utf-8")
    if old not in text:
        raise InfraError(f"{path}: the fixture changed; expected text not found")
    target.write_text(text.replace(old, new), encoding="utf-8")


def create_trial_repo(destination: Path) -> Path:
    """Write the two-branch trial repository into ``destination`` (which must not exist)."""
    if shutil.which("git") is None:
        raise InfraError("git is not installed")
    if destination.exists():
        raise InfraError(f"{destination} already exists; choose a new folder")
    shutil.copytree(fixtures_root() / "projects" / "sap-commerce-flows", destination)
    (destination / "README.md").write_text(_README, encoding="utf-8")
    orders = destination / ORDERS
    orders.parent.mkdir(parents=True, exist_ok=True)
    orders.write_text(_ORDERS_MAIN, encoding="utf-8")
    _git(destination, "init", "--quiet", "--initial-branch=main")
    _git(destination, "add", "--all")
    _git(destination, "commit", "--quiet", "--message", "Synthetic SAP Commerce trial repository")
    _git(destination, "switch", "--quiet", "--create", BRANCH)
    orders.write_text(_ORDERS_CHANGE, encoding="utf-8")
    _replace(destination, ITEMS, _REMOVED_ATTRIBUTE, "")
    _replace(
        destination,
        PROCESS,
        '<transition name="OK" to="sendOrderToErp"/>',
        '<transition name="OK" to="waitForErp"/>',
    )
    _replace(destination, PROJECT, "shop.fraud.threshold=500", "shop.fraud.threshold=900")
    _git(destination, "add", "--all")
    _git(destination, "commit", "--quiet", "--message", "Skip the ERP send for trusted orders")
    _git(destination, "switch", "--quiet", "main")
    return destination
