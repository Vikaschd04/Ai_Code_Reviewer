import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import { createProject, env, signIn } from "./helpers";

// P13 S1 browser journey on the real stack (API, worker, Temporal, analyzers). Azure DevOps is
// the labelled fake started by `make test-e2e` (crp_devtools.testing.fake_azure_devops). Its
// /_fake/* control endpoints create commits and pull requests and deliver service-hook events to
// the subscriptions refactorX created.

const ADO = env("CRP_E2E_ADO_URL");
const ORGANISATION = env("CRP_E2E_ADO_ORG_URL");
const TOKEN = env("CRP_E2E_ADO_PAT");
const REPO = "Commerce/storefront";
const ITEMS = "core-customize/hybris/bin/custom/shopcore/resources/shopcore-items.xml";
const DELIVERY_INSTRUCTIONS = [
  '        <attribute qualifier="deliveryInstructions" type="java.lang.String">',
  '          <persistence type="property"/>',
  "        </attribute>",
  "",
].join("\n");
const ORDERS_MORE = [
  "package shop;",
  "",
  "public class Orders {",
  "    public boolean paid(String status) {",
  '        return status == "PAID";',
  "    }",
  "",
  "    public boolean bulk(String kind) {",
  '        return kind == "BULK";',
  "    }",
  "}",
  "",
].join("\n");

async function control(request: APIRequestContext, path: string, data: object) {
  const response = await request.post(`${ADO}/_fake/${path}`, { data });
  expect(response.ok(), await response.text()).toBeTruthy();
  return (await response.json()) as Record<string, unknown>;
}

async function fakeState(request: APIRequestContext) {
  const response = await request.get(`${ADO}/_fake/state?repo=${REPO}`);
  return (await response.json()) as {
    statuses: { state: string; iterationId?: number; pull: number | null }[];
    threads: { comments: { content: string }[] }[];
    subscriptions: { eventType: string }[];
  };
}

async function noOverflow(page: Page) {
  const overflow = await page.evaluate(
    "document.documentElement.scrollWidth - document.documentElement.clientWidth",
  );
  // On failure, name the widest elements that stick out (design review aid).
  const offenders =
    overflow === 0
      ? []
      : await page.evaluate(`[...document.querySelectorAll("body *")]
          .filter((el) => !el.closest(".sidebar"))
          .filter((el) => el.getBoundingClientRect().left + el.scrollWidth > document.documentElement.clientWidth + 1)
          .slice(-5)
          .map((el) => el.tagName + "." + el.className + " " + (el.textContent || "").slice(0, 40))`);
  expect(overflow, JSON.stringify(offenders)).toBe(0);
}

async function section(page: Page, name: string) {
  await page.getByRole("navigation", { name: "Sections" }).getByRole("link", { name }).click();
}

test("Azure DevOps: connect with a token, review a pull request, report on it", async ({
  page,
  request,
}) => {
  test.setTimeout(600_000);
  await signIn(page);

  // Connect the organisation: the sign-in is tested first and never shown again.
  await page
    .getByRole("navigation", { name: "Primary" })
    .getByRole("link", { name: "Repositories" })
    .click();
  const connect = page.getByTestId("ado-connect");
  await expect(connect).toBeVisible();
  await page.getByTestId("ado-url").fill(ORGANISATION);
  await page.getByTestId("ado-token").fill("not-the-right-token-0123456789");
  await page.getByTestId("ado-submit").click();
  await expect(connect.getByRole("alert")).toContainText("did not accept this sign-in");
  await page.getByTestId("ado-token").fill(TOKEN);
  await page.getByTestId("ado-submit").click();
  const organisation = page.getByTestId("ado-organisation");
  await expect(organisation).toContainText("contoso");
  await expect(organisation).toContainText(REPO);
  await expect(page.getByText(TOKEN)).toHaveCount(0);
  await organisation.getByText("Connection details").click();
  await expect(organisation).toContainText("Token ending");
  await page.screenshot({ path: "test-results/screens/p13-repositories.png", fullPage: true });
  await page.getByRole("button", { name: "Switch to dark theme" }).click(); // design review
  await page.screenshot({ path: "test-results/screens/p13-repositories-dark.png", fullPage: true });
  await page.getByRole("button", { name: "Switch to light theme" }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await noOverflow(page);
  await page.screenshot({
    path: "test-results/screens/p13-repositories-mobile.png",
    fullPage: true,
  });
  await page.setViewportSize({ width: 1280, height: 900 });

  // Connect the repository to a project: service hooks are created, the default branch reviewed.
  await createProject(page, `P13 Azure DevOps ${Date.now()}`);
  await section(page, "Settings");
  const picker = page.getByTestId("github-connect-repo").getByRole("combobox");
  await picker.selectOption({ label: REPO });
  await page.getByRole("button", { name: "Connect and review" }).click();
  const repository = page.getByTestId("github-repository");
  await expect(repository).toContainText(REPO);
  await expect(repository).toContainText("Azure DevOps");
  await expect(page.getByTestId("hooks-ready")).toBeVisible();
  expect((await fakeState(request)).subscriptions).toHaveLength(3);
  await page.getByTestId("setting-publish_checks").check();
  await expect(page.getByTestId("setting-publish_pull_requests")).toHaveCount(0); // GitHub only
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText("Saved.")).toBeVisible();
  await page.screenshot({ path: "test-results/screens/p13-project.png", fullPage: true });
  await section(page, "Uploads");
  const rows = page.getByTestId("code-review-row");
  await expect(rows.first()).toContainText("main at", { timeout: 30_000 });
  await expect(rows.first()).toContainText("Complete", { timeout: 180_000 });

  // A pull request arrives through a service hook.
  await control(request, "commit", {
    repo: REPO,
    branch: "feature/bulk",
    files: { "src/main/java/shop/Orders.java": ORDERS_MORE },
    // P13 S2: the same change removes an item attribute, a change to the SAP model.
    replace: { [ITEMS]: [DELIVERY_INSTRUCTIONS, ""] },
    message: "bulk orders",
  });
  await control(request, "pull", { repo: REPO, number: 12, branch: "feature/bulk", title: "Bulk" });
  const delivered = await control(request, "deliver", {
    repo: REPO,
    event: "git.pullrequest.created",
    number: 12,
  });
  expect(delivered.outcome).toBe("accepted");
  const pullRow = rows.filter({ hasText: "Pull request #12" });
  await expect(pullRow).toContainText("Complete", { timeout: 180_000 });
  await expect(pullRow).toContainText("Posted to Azure DevOps");
  await pullRow.getByRole("link").click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Pull request #12");
  await expect(page.getByTestId("review-new")).toContainText("2 new problems");
  await expect(page.getByTestId("review-publish")).toContainText(
    "A status and a summary comment were posted.",
  );
  await expect(page.getByRole("link", { name: "Open on Azure DevOps" })).toBeVisible();
  const sap = page.getByTestId("review-sap");
  await expect(sap).toContainText("1 SAP Commerce change");
  await expect(sap.getByTestId("sap-change")).toHaveText([
    /Removed\s*Item attribute Order\.deliveryInstructions removed/,
  ]);
  await expect(sap).toContainText("shopcore-items.xml:18");
  const impact = page.getByTestId("review-impact"); // P13 S3a
  await expect(impact.getByTestId("impact-flow")).toHaveCount(1);
  await expect(impact.getByTestId("impact-flow")).toContainText("High risk");
  await expect(impact.getByTestId("impact-flow")).toContainText("ShopErpOrder");
  await impact.getByText("How it is connected").click();
  await expect(impact).toContainText("Outbound sync stream erpOrderStream streams it");
  await page.screenshot({ path: "test-results/screens/p13-review.png", fullPage: true });
  await page.getByRole("button", { name: "Switch to dark theme" }).click();
  await page.screenshot({ path: "test-results/screens/p13-review-dark.png", fullPage: true });
  await page.getByRole("button", { name: "Switch to light theme" }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await noOverflow(page);
  await page.screenshot({ path: "test-results/screens/p13-review-mobile.png", fullPage: true });

  const state = await fakeState(request);
  const status = state.statuses.find((s) => s.pull === 12);
  expect(status?.state).toBe("succeeded"); // report only: no threshold set
  expect(status?.iterationId).toBe(1);
  expect(state.threads).toHaveLength(1);
  expect(state.threads[0]?.comments[0]?.content).toContain("2 new problems");
  expect(state.threads[0]?.comments[0]?.content).toContain(
    "SAP Commerce changes (1): Type system: 1 removed.",
  );
});
