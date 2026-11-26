# User experience specification

Product name: **refactorX** (user-facing everywhere; internal identifiers such as `crp_*` packages and `CRP_*` settings are unchanged — ADR 0011).

## Design system (modern, minimal, consistent — owner request 30 September 2026)

All styling lives in `apps/web/src/styles.css` and uses only its tokens:

- **Type:** Inter (self-hosted, variable) for UI, JetBrains Mono for code/paths. Scale 12 / 13 / 14 (body) / 16 / 20 / 24 / 36 px with fixed line heights; weights 400 / 500 / 600 (700 only for the brand and the sign-in headline).
- **Spacing:** 4 px grid — 4, 8, 12, 16, 20, 24, 32, 40, 48. Page padding 32 px (24 px under 1100 px, 16 px under 768 px); sections 24 px apart; card padding 20 px (16 px on phones); 16 px between blocks inside a card; 8 px between a heading and its own text.
- **Controls:** heights 32 / 36 / 44 px; radii 6 (small), 8 (controls, inner panels), 12 (cards) and full (badges, pills).
- **Colour:** neutral surfaces with hairline borders and one accent (indigo → violet on primary buttons). Dark and light themes share every non-colour token and follow the OS preference with a toggle.
- **Futuristic backdrop (all pages):** slowly drifting aurora glows (indigo, cyan, violet) and a fine grid that fades out from the top, both fixed behind the content (`body::before/::after`); frosted, translucent sidebar, top bar and cards; a thin light beam under the top bar; a soft glow on primary buttons and the logo. Sign-in adds a rotating orbit glow behind a gradient-edged card. Decoration never carries information, stops moving under `prefers-reduced-motion`, disappears in forced-colours mode and never widens the page.
- **Rules:** containers own spacing (flex/grid `gap`); elements carry no margins; no inline styles except data-driven values (bar widths, severity colours, graph coordinates); no one-off sizes. Reuse `PageHeader`, `SectionHeader`, `card` / `card-head` / `card-title` / `card-sub`, `Disclosure`, `StatusBadge` / `StatusIcon`, `FileLocation`, `.stack` / `.row` / `.media` / `.grid-*` instead of new CSS. Tabs are underlined; tables use 12 px sentence-case headers and name-first file locations with the full path for assistive technology.
- **Responsive:** 1100 px (4-up grids become 2-up, side panels stack), 900 px (sign-in becomes one column), 768 px (sidebar becomes a top navigation row, single-column cards, tables scroll inside their frame, never the page).

## Reviewer-first presentation (product rule for all current and future screens)

refactorX is built for a global audience of reviewers, team leads and developers, not for the people who operate it. Every screen, including future phases (AI investigation, fixes, Git, policies), follows these rules:

1. **Show what a reviewer needs to act:** what was found, how severe it is, where it is (file name first), why it matters, how to fix it, what changed since the last review and what the team decided.
2. **Plain language.** Use the product vocabulary in `apps/web/src/lib/labels.ts`: *review* (not scan), *upload* (not snapshot), check names such as "Security patterns", "Dependencies, secrets & containers" or "Deployment & configuration" (not engine ids), "Complete / Partly complete / Waiting / In progress", "Fixed / Still present / Not rechecked", "Not a problem" (false positive), "Acknowledged" (triaged). Server text that says "scan" is reworded in the UI.
3. **Technical provenance is one click away, never in the way.** Engine and rule versions, rule-set ids, fingerprints, snapshot hashes, policy versions, cache statistics, compatibility tables and resolution details live in a collapsed **"Technical details"** disclosure (`Disclosure` component) — still available for audit, never deleted.
4. **Operational pages are for administrators only.** Service readiness and diagnostics appear under *Administration → System status* for operators; demo and member users never see them. Developer-only affordances (CLI commands, local runner, token file paths) appear only in the local development environment.
5. **Honesty is not simplified away:** partial results, files that could not be checked and limitations are still stated — in plain words, with the detail behind the disclosure.
6. **Every screen is checked visually** in light, dark and mobile (390 px, no horizontal page scroll) by `apps/web/e2e/ui-tour.spec.ts` screenshots before a change is complete.

## Implemented in P00

Sign-in (local token → HttpOnly session), Overview (live readiness table with icon+text status, workflow diagnostic with an explicit "no code analysis" note, scope statement), Projects (list with "Synthetic fixture" labels, create form), capability-driven navigation where future screens are disabled with their phase and reason. Semantic tables with captions and row headers, labelled controls, `aria-live` regions, focus moved to the page heading on navigation, light/dark colour schemes. Verified by vitest, Playwright E2E and screenshots (P00 report).

## Implemented in P01 (redesign)

Dark-first "deep space" design system (glass surfaces, gradient accents, grid backdrop) with a light theme toggle that respects the OS preference; sidebar navigation (Dashboard, Projects, Operations; planned capabilities greyed out with their phase), breadcrumb top bar, skip link, focus moved to each page's heading. Screens: dashboard (stat tiles, project cards with severity stacked bars), projects list/create, project workspace (overview with severity bars, ZIP drag-and-drop upload with byte progress and rejection details, local-runner command with copy button, snapshots, scans), snapshot scope review (identity, scope, language bars, technology indicators with confidence, manifest explorer with disposition filters, untrusted-instructions notice), scan (live pipeline via SSE, engine cards with coverage meters, severity and category charts, limitations, findings with severity/engine/category/search filters, coverage table), finding detail (highlighted source span, masked secrets, rule guidance, evidence), operations (readiness + diagnostic). Severity uses fixed status colours plus distinct glyphs and text labels; charts use 2 px segment gaps, legends with counts and tooltips; `prefers-reduced-motion` disables animation; `forced-colors` adds outlines.

## Implemented in P02

Scan page: six-stage pipeline (Structure, Graph, PMD, ESLint, Opengrep, Trivy), engine cards with rule counts, cache reuse ("N reused · M run" or "not cacheable") and offline vulnerability-DB age/staleness; findings table with dependency locations (`pom.xml · dependency`, never an invented line), "also reported by" correlation, issue status column and issue-status filter; coverage rows mark cached results; header actions JSON/SARIF download, Re-run (cache reuse) and Full rescan; Compare tab (selectable base scan, six group tiles with explanations, per-group table with reasons, engine compatibility table, notes). Finding page: dependency panel (package, installed, fixed-in, advisory, status, PURL), correlated findings, guidance source labelled (catalog or offline Trivy DB), triage panel (status, owner, reason, exception expiry ≤ 1 year, optimistic version, history timeline; locked with an explanation for RESOLVED/FIX_PROPOSED). Project page: Issues tab (status tiles as filters, recheck-state filters with counts, search, paged table linking to the latest finding) and Architecture tab for the latest snapshot. Snapshot page: "Scope & files" and "Architecture" tabs. Architecture view: build tiles, edge-classification legend (line style + icon + label + count), module map SVG (keyboard-focusable nodes, ≤24 modules) with a module-dependency table, node search, bounded radial neighborhood SVG (1–2 hops, kind glyphs, dashed/dotted lines for non-resolved edges) with a full relation table including evidence path/line/text, impact list with caveats, resolution-gap list. Reviewed in light and dark themes (E2E screenshots).

## Implemented for refactorX (30 September 2026)

Sign-in page with product introduction, **Try the demo** (shared demo workspace, no token) and access-token sign-in with an environment-appropriate hint. Overview: welcome, "Try the sample project" (one-click dry run: create the sample, freeze it, review it) and "Review your own code" cards when empty; otherwise stat tiles (projects, findings, critical & high, reviews) and project cards without hashes. Demo banner on every page for the demo account. Projects: list (name, sample badge, description, created) plus create form and sample card. Project: tabs Overview · Issues · Architecture · Reviews (numbered "Review 1…") · Uploads · Upload code; upload success offers **Start review**. Upload page: files/languages/technologies cards, file list with Reviewed/Skipped filters and plain skip reasons, technical details disclosure. Review results: progress steps with check names, severity and type charts, "What was checked" disclosure (per-check coverage, limitations, nested technical details), findings with file-name-first locations and merged duplicates ("Also found by…"), Files checked, Changes (New / Fixed / Still present / Couldn't verify). Finding: code, why it matters, how to fix, vulnerable-library card, decision panel with readable history, technical details. Architecture map: files/parts/connections, modules map with an optional table, search, neighbourhood and impact, technical details. System status (administrators): plain headline, service table, advanced pipeline test. Mobile: compact top navigation, two-column tiles.

## Implemented in P03 (AI review)

Project tab **AI review**: when the server has no provider, one plain card ("AI review is not set up on this server"; setup steps only for administrators). Otherwise the project's sharing decision: off by default with a short explanation of what would be sent, a required confirmation checkbox and **Switch on AI review** for admins ("A workspace admin can switch it on" for others); when on, a compact "AI review is on" row with **Switch off**. Then two cards, **Ask about this code** (question box) and **Review files with AI** (search and pick up to five files as chips), and **Earlier questions and reviews** (request, result badge, time) with the share of the monthly allowance used. Run page: title is the question or "Review of …"; while running, a live card with lookups so far and **Stop**; results show the answer or summary with an evidence badge (**Checked against your code** / **Not verified** / **References did not match**), cited lines as file-name-first locations with each check result and the quoted code as inert text, a verdict for finding reviews (**Real problem** / **Likely not a problem** / **Not sure**), problems found (severity, category, what can go wrong, when, how to fix, to confirm, AI confidence) with discarded suggestions collapsed, a "How to read this" card with the limits, and technical details (service, model, instructions version, calls, tokens, cost or "unknown", file sections read, step timeline). Finding page: an **AI second opinion** card (only when AI is set up). The sidebar note says code leaves the server only for AI review in projects where an admin switched it on. Reviewed in light, dark and mobile screenshots (`p03-*.png`).

## Implemented in P04 (platform packs)

Reviews and the Architecture tab of SAP Commerce or Salesforce uploads show a **Platform support** card per platform: name, version badge (**Version 2211.28**, **Version … · not validated**, or **Version not declared**), **Experimental**, a one-line summary of mapped components and connections, each capability with a covered / partly covered / not covered icon and its reason (build and org validation always say they were not run), notes such as refused or malformed files, and collapsed technical details (supported versions, where the version was read, adapter, rule IDs, relation counts). The checks **Salesforce Apex** and **Platform configuration** appear in progress, "What was checked", the findings filter and the Changes table only when they had files to check. The Architecture map labels SAP extensions and Salesforce packages as modules, offers "Framework component" in the kind filter, names component types (Spring bean, Item type, Apex class, …) and relations in plain words, and counts configuration links separately from code links. Reviewed in light, dark and mobile screenshots (`p04-*.png`).

## Implemented in P05 (fixes)

Finding page: a **Fix** card appears only when an automatic fix exists for that rule. It explains in one sentence that the fix changes a copy and never the upload, offers **Prepare fix: …** (or says in plain words why this occurrence has no automatic fix) and lists earlier fixes with their status (Proposed, Checking, Checks passed, Checks failed, Rejected).

Fix page (`#/fixes/:id`), reached from the card or the project's **Fixes** tab:
- **Header:** title, the finding it fixes, severity, status, and **Patch** / **Summary** downloads.
- **Change card:** file name first, lines changed, a one-sentence explanation, and a line-numbered diff. The diff is inert text; added and removed lines have +/− signs and hidden "Added:"/"Removed:" labels, so colour is never the only cue. A **What to watch** note says what could behave differently.
- **Edit the fix:** a collapsed editor for the replacement lines. It says that silencing a check or weakening tests is refused and that saving resets the checks; a refused edit shows the reason.
- **Checks card:** the five steps with icon and text. "Patch applies to this upload", "Changed file still parses" and "Checks no longer report the problem" can pass or fail. "Project tests" and "Build or deployment" always show **Not run** with a plain reason. It also shows a summary, **Run checks** / **Check again** with "N of 5 checks left", **Stop** while checking, and a notice when results belong to an earlier version of the fix.
- **What this fix is:** the labels "Applies to this upload only…", "Not validated yet" or "Source checks passed for this exact patch", and "Not compiled, built or tested…", plus how to apply the patch (`git apply -p1` in a copy of exactly this upload) and **Reject** with a reason.
- **Technical details** (collapsed): fix type, upload, file-before/after and patch hashes, rule, date.

The sidebar no longer lists "Fix workbench" under *Coming soon*. Checked in light, dark and mobile (390 px, no horizontal scroll) by `apps/web/e2e/p05-fixes.spec.ts` screenshots `p05-*.png`.

## Implemented in P06 (GitHub)

- **Administration → GitHub** (workspace admins; shown when the server has a GitHub App): a plain "GitHub is not set up" card with setup steps for admins otherwise. Two numbered steps — **Install on GitHub** (new tab) and **Confirm access** (GitHub asks, then returns; the one-time code is removed from the address) — a result note ("Linked acme."), and one card per linked account with its repositories (private, no longer shared, connected project or "Not connected"), **Refresh list** and **Unlink** (with confirmation).
- **Project → GitHub tab**: connect a repository (choose from linked accounts → **Connect and review**); once connected, a repository card (connected/not available with the reason, **Review latest commit**, **Review pull request** by number, **Disconnect repository** with confirmation), **What refactorX does** (checkboxes for pushes, pull requests, forks, posting a check and comment, fix pull requests; failing threshold; full re-check interval; read-only with "A workspace admin can change these" for others) and **Reviews of this repository** (what — "main at abc1234" or "Pull request #7: title" — status, "2 new problems · 1 fixed", posted to GitHub, started). The list refreshes every 10 s, every 2 s while something runs.
- **Review page** (`#/reviews/:id`): title, "Compared with the merge base … of main" / "the last reviewed commit", status, **Open on GitHub**, **Stop** while running; tiles New / Fixed / Still present / Not rechecked; new and fixed problems (title, file name first with line, severity) linking to findings; **What changed** (counts, configuration-change note, collapsed file lists including renames and dependent files); **On GitHub** (posted, failed with reason, or nothing posted); collapsed technical details (commits, trigger, reuse, upload, replacement review).
- **Uploads** captured from GitHub show "From GitHub: acme/shop · main · commit abc1234" and, under technical details, how the capture was checked against the commit; new file reasons: symbolic link, submodule, Git LFS, left out of GitHub's download, differs from the commit.
- **Fix page**: **Open pull request** when allowed, then "Pull request #N on GitHub"; otherwise the plain reason (not allowed by an admin, fork, checks not passed).
- The "Coming soon" sidebar list is gone (nothing planned remains). Checked in light, dark and mobile (390 px, no horizontal page scroll) by `apps/web/e2e/p06-github.spec.ts` screenshots `p06-*.png`.

## Implemented in P13 S1 (Azure DevOps)

- **Administration → Repositories** (renamed from "GitHub"; shown when the server has a GitHub App
  or can store credentials):
  - the GitHub card;
  - **Connect Azure DevOps**:
    - organisation address, with a hint naming the allowed Server hosts;
    - **Sign in with**: personal access token, or Microsoft Entra app (tenant, client id, client
      secret);
    - collapsed "What access refactorX needs";
    - **Test and connect**: nothing is saved when the test fails.
  - When one provider is not set up, a one-line note with collapsed setup steps.
  - One card per organisation:
    - Connected / **Needs attention** with the plain reason;
    - **Refresh list**, **Replace sign-in** (tested first), **Remove** (with confirmation:
      removes the service hooks);
    - the repository table;
    - collapsed connection details: address, "Token ending …" or "Entra app …", REST version.
      Never the secret.
- **Project → Settings**:
  - **Connect a repository**: repositories grouped by GitHub and Azure DevOps.
  - The repository card names the provider. For Azure DevOps it shows either "Azure DevOps tells
    refactorX about pushes and pull requests", or a warning that changes are not yet reported.
    Admins then get **Try again** and collapsed manual steps (events, address, user, and the
    password only on **Show the password**).
  - Settings say "Post a status and one summary comment on Azure DevOps" ("The status only
    informs unless your branch policy requires it") and "Mark the status failed…". Fix pull
    requests are not offered for Azure DevOps.
- **Reviews and review page**: "Posted to Azure DevOps", **Open on Azure DevOps**, **On Azure
  DevOps** ("A status and a summary comment were posted.").
- Checked in light, dark and mobile (390 px, no horizontal page scroll) by
  `apps/web/e2e/p13-azure-devops.spec.ts`, screenshots `p13-*.png`.

## Implemented in P13 S2a (SAP Commerce changes)

- **Review page, SAP Commerce projects:** a card **N SAP Commerce changes** under the new
  problems.
  - A line of counts per area (Type system, Business processes, APIs, Jobs, Integrations, Search,
    Configuration, Spring wiring, Events), areas with removals first.
  - The first eight changes, each with a **Removed** / **Changed** / **Added** badge, a
    plain-language label (for example "Item attribute Order.deliveryInstructions removed") and
    its file location. The rest under **N more**.
  - A collapsed "What this covers".
  - "No SAP Commerce changes" when the models match.
  - The card is absent for non-SAP uploads and for first reviews.
- **What changed:** paths in the changed-files lists and the configuration note now wrap, so
  long SAP paths never widen the page at 390 px.
- **Architecture → relations:** plain names for the SAP model's components and relations (for
  example "continues to", "starts process", "value from").
- Checked in light, dark and mobile by `apps/web/e2e/p13-azure-devops.spec.ts` (`p13-review*.png`).
  Its overflow check now names the elements that stick out.

## Implemented in P13 S3a (business impact)

- **Review page, SAP Commerce projects:** a card **N business flows can be affected** above the
  SAP Commerce changes. One row per flow:
  - a **High / Medium / Low risk** badge, the kind (Business process, Integration, API, Scheduled
    job, Search) and the name;
  - "Because: …" (the changes that reach it);
  - how it was found: SAP configuration, or code references that can over-reach;
  - new serious problems on the way;
  - a collapsed **How it is connected**: each hop in plain words ("Outbound sync stream
    erpOrderStream streams it") with its file location.

  Below the rows:
  - collapsed **N changes reached no business flow**;
  - collapsed **What the source model cannot see**;
  - the note "Risk weights are provisional until an SAP Commerce expert reviews them".
- With no flow reached, the card says so and that this is not proof that nothing breaks. It
  never says "safe".
- Checked in light, dark and mobile by `apps/web/e2e/p13-azure-devops.spec.ts`
  (`p13-review*.png`).

## Implemented in P08 (fix workspaces)

- **Project → Fix workspaces tab:** what a workspace does in one sentence, **New workspace** (on the latest upload), and a list (title, "On shop.zip", files changed, last check, updated).
- **Finding page → Fix in a workspace:** **Open in workspace** reuses the newest workspace on the finding's upload (or creates one) and opens the file at the finding's line.
- **Workspace page** (`#/workspaces/:id`):
  - **Header:** title, "Your fixes on top of shop.zip. The upload itself is never changed.", a status badge (Draft, Checking, Checked, Delivered: downloaded or sent as a pull request) and downloads: **Patch**, **Changed files**, **Full project**, **Summary**.
  - **Issues tab:**
    - **Check my changes** explains what is checked: "TypeScript is type-checked; nothing is built, run or tested, and Java is not compiled." Under the tiles, a type-check line: "No new type errors" or "N new type errors" (collapsed list with file, line and message, linking into the editor), type errors fixed, and "N imports of packages that are not installed could not be checked"; otherwise the plain reason it did not run. Tiles: Fixed, Still present, **Hidden, not fixed** and New problems; new problems link into the editor. A notice says when results belong to an earlier version of the changes; **Stop** while checking.
    - **Issues to fix:** search, severity, last result, "Automatic fix available". A table with checkboxes; **Fix N selected automatically**, **Select all with an automatic fix**, and per row **Edit** and **Fix all like this**. The result note says how many issues were fixed and, collapsed, why the others were skipped.
  - **Changes tab:** changed files (Changed/Added/Deleted, file name first, a warning mark when a policy flag applies), **History** (collapsed), and a comparison of the selected file — **Side by side** (upload left) or **Inline** (default below 1,100 px). Unchanged lines are collapsed and word changes highlighted. Also **Edit** and **Undo changes to this file**.
  - **Edit tab:** **Open a file** (search the upload, files changed here, **Add a new file**). The code editor has line numbers, search, Ctrl/⌘+S to save and colouring for Java/Apex, JavaScript/TypeScript, XML and JSON. Under it: **Save**, **Discard edits**, **Undo all changes to this file** and **Delete file**, plus warnings after saving ("Adds a marker that hides problems… counted as hidden, not fixed"). Beside it, **Issues in this file** jump to their line. Files that cannot be edited say why (binary, too large, not stored, not UTF-8). Leaving with unsaved changes asks first.
  - **Technical details** (collapsed): upload and commit, content digest, dates, **Download as one commit** for `git am`, and how to apply the patch.
- **AI suggestions (when the project's AI switch is on and the server has a provider):** **Ask AI** on each issue with a line (issue queue and "Issues in this file"). The editor's side column then shows **AI suggestions** per issue, polling while they are prepared, with **Stop**. Each suggestion shows:
  - an "AI suggestion" badge, title, confidence, explanation and "What to watch";
  - its diff;
  - the five checks with icons ("Patch applies…", "Changed file still parses", "Checks no longer report the problem", and "Project tests" / "Build or deployment" not run);
  - **Apply to this file**, disabled while the editor has unsaved edits, then "Applied"; or "Not applied: …" with the reason (for example the change policy refusing a suppression);
  - the label "AI suggestion: review it before applying. Not compiled, built or tested."

  Without AI, the side column says why in one line.
- **Pull request on GitHub** (Changes tab, only for uploads from a connected repository): **Open pull request** when the current changes were checked ("One commit with all your changes on the reviewed branch, only if it has not moved since the review. Nothing is merged."), then "Pull request #N on GitHub"; otherwise the plain reason (not allowed by an admin, fork, check your changes first, make a change first); earlier pull requests for older versions are listed.
- **Upload page → Compare tab:** choose another upload; counts (added, changed, removed, moved), the list of changed files, and each file side by side or inline.
- The editor and grammars load only on these pages. Code is inert text. Checked in light, dark and mobile (390 px, no horizontal page scroll; on phones the issue table shows severity, result and **Edit** under the title) by `apps/web/e2e/p08-workspace.spec.ts`, screenshots `p08-*.png`.

## Implemented in P10 (architecture metrics)

- **Upload → Architecture tab → Structure health** (under the architecture map): "How tangled and how flexible the parts of your code are (Java packages and folders). Measured from the code; nothing is guessed."
  - **Tiles:** Parts, Cycles, Hard to change, Unused abstractions; warnings use a tone and an icon.
  - **Cycles:** members, then "Cut: a → b (2 imports)", marked approximate for large tangles. When there are none: "No cycles between parts."
  - **Needs attention:** the part, badges (In a cycle, Hard to change, Unused abstraction) and a one-line reason.
  - **Collapsed:** "All parts and their measurements" (Ca, Ce, instability, abstractness, distance; — when not measurable; a definitions note after R. C. Martin) and a "Dependency matrix" of the 12 most connected parts, with cycle cells tinted and titled.
- Checked in light and mobile (390 px, no horizontal page scroll) by `apps/web/e2e/p02-analysis.spec.ts`, screenshots `p10-structure-health*.png`.

## Simplified navigation and Insights (10 October 2026; ADR 0022, docs/PRODUCT_SIMPLIFICATION.md)

This section supersedes the per-phase tab lists above where they differ.

- **Project tabs (six):** Overview, Issues, Insights, Fixes, Uploads, Settings. Settings is shown
  to members only. Old links (`?tab=architecture`, `nfr`, `ai`, `workspaces`, `github`,
  `reviews`, `upload`, …) redirect to the new tab, and to the right Insights view.
- **Overview:** "Latest review" (findings by severity, files reviewed) and "NFR health and next
  steps": the six areas with a plain state (Needs attention, Could be better, No problems found,
  Not enough evidence) and the three most important checkpoints to resolve.
- **Insights** (ADR 0024): views NFR checkpoints (default) and Architecture. The NFR
  questionnaire was removed; old `nfr` links open the checkpoints.
  - "NFR health by area" tiles (state, how many to resolve and passed; a tile scrolls to its
    area); "Improvement plan" (optional, labelled AI) when something needs work. It shows ordered
    steps with area, effort and what each is based on, plus "N suggestions removed for lack of
    evidence" (collapsed, with reasons) and a provenance note.
  - "N checkpoints to resolve": cards with the status (Needs attention / Not found), priority,
    area, what was found, why it matters, "How to resolve it" steps (stack-specific first), the
    issues behind it (collapsed), "Start fixing" (issues; primary only for high priority; opens a
    fix workspace narrowed to those issues, "Showing the issues of one NFR checkpoint") and
    "Handled outside this code?" (missing mechanisms; a reason, saved with the author, shown as
    the team's statement, with undo).
  - "All checkpoints by area": one collapsed row per checkpoint with its status (In place, No
    issues found, Handled elsewhere, Not checked, …); opening it shows the evidence with file and
    line. "Not applicable here" lists the rest in one line. "In the upload but not checked by
    refactorX" lists Helm charts, Terraform security settings and load-test scripts when present.
    "Ask about this code" shows only when AI is on for the project.
- **Fixes:** fix workspaces; earlier single fixes collapsed and shown only if any exist. The
  finding page offers one "Fix this" card (fix workspace). Its AI second opinion shows only when
  AI is on, or when earlier opinions exist.
- **Uploads:** upload (and, in local development, the folder runner), the uploads, the reviews,
  and GitHub reviews when a repository is connected.
- **Settings:** AI for this project, the GitHub connection, and deleting the project.
- The sidebar has no "Coming soon" list; capabilities stay on System status for operators.
- Checked in light, dark and 390 px by `e2e/insights.spec.ts` and `e2e/p12-nfr.spec.ts` (screenshots `insights*.png`, `p12-nfr*.png`).


## AI model and API key in Settings (14 October 2026; ADR 0026)

- Shown in **Settings** below "AI review is on" once an admin switches AI review on (members see
  the saved model without actions; nothing is shown while AI is off).
- Form: "Provider" (Anthropic; UnoRouter marked "(free models)"), "Model" (Claude models with
  "Recommended" and short notes; free models marked "— free"), the provider's data note, "API key"
  (password field, where to get a key), "Test and save" ("Testing the key…" while busy) and the
  line "The key is tested first, stored encrypted, used only for this project and never shown
  again." A refused key shows the plain reason in an error alert; nothing is saved.
- Saved: "In use" (or "Saved, not in use" with "Use this model"), the model and provider, "Key
  ending ····", when it was tested, "Change model or key" (opens the form on the saved choice) and
  "Remove key". The AI review line names the model with "your key".
- When the server cannot store keys, a warning names `CRP_SECRETS_KEY` for the administrator.
- Checked in light, dark and 390 px by `e2e/ai-model.spec.ts` (screenshots `ai-model-*.png`).

## Fix a checkpoint automatically (28 October 2026; ADD-A1)

- Insights, on a checkpoint that needs attention: "Fix N issues automatically" (all of its issues
  have a safe fix) or "Fix N of M automatically" (primary button); "Start fixing" becomes the
  secondary action when an automatic fix exists. One click opens the fix workspace on the newest
  reviewed upload, applies the fixes, starts the check and shows the checkpoint's issues.
- The workspace shows once: "Fixed N issues automatically. M issues skipped." with the reasons
  collapsed, and "A check of the changes was started; see “Check my changes”" (or why no check
  started). Selecting the same issues again skips them as already changed.
- AI suggestions placed on the file's real lines show a muted note ("The suggestion named line 3;
  the lines are at 2.").
- Checked in light, dark and 390 px by `e2e/fix-checkpoint.spec.ts` (screenshots
  `fix-checkpoint-*.png`).

## Dependency upgrades (28 October 2026; ADD-A2, ADR 0027)

- "Libraries have no known vulnerabilities": "Fix N of M automatically" counts the Maven
  vulnerabilities with a published fix; npm lockfile findings stay hand fixes (their reason says
  why when selected).
- The workspace shows one change, "Upgrade log4j-core 2.14.1 to 2.25.4", with the other
  vulnerabilities of the library as "Fixed by the same change"; the check confirms each one.
- Checked by `e2e/fix-checkpoint.spec.ts` (`fix-dependencies.png`).

## Duplicate code (28 October 2026; ADD-A3)

- Reviews list the check "Duplicate code" (tool PMD CPD). A finding reads "Duplicated code (24
  lines, 2 copies)" with "These 24 lines are also in …" naming the other copies.
- Insights: the checkpoint "Logic is not copy-pasted" (Architecture and maintainability) with steps
  to move the shared logic into one place; no automatic fix is offered.
- Checked by `e2e/duplicates.spec.ts` in light, dark and 390 px (`duplicates*.png`).

## Fix first (28 October 2026; ADD-A4)

- Insights (NFR checkpoints), after "NFR health by area": "Fix first" lists up to 10 issues across
  checkpoints (severity chip, title, file, "Safe automatic fix" chip, checkpoint and the one-line
  reason). Buttons (members): "Fix the N safe ones automatically" (primary; fixes, starts the
  check, opens the workspace on these issues) and "Open these in a fix workspace".
- Checked by `e2e/fix-checkpoint.spec.ts` (`fix-first.png`, `fix-first-mobile.png`).

## Review summary in a fix workspace (28 October 2026; ADD-A5)

- Changes tab, first card: "Review summary" — "Needs a person" (a short list, most important
  first), "Impact" (how many files use the changed files directly and through them, the parts,
  "Tests to run", the files collapsed, and the source-level limit), "Copy as Markdown".
- Checked in dark and 390 px by `e2e/fix-checkpoint.spec.ts`.

## Health over time (28 October 2026; ADD-A6)

- Overview, after "NFR health and next steps", once a project has two reviews: "Health over time"
  with three tiles (open issues, critical and high, checkpoints needing work; each with the change
  since the previous review in words), a column chart of open issues per review (critical and high
  on the baseline; validated ramp tokens `--trend-strong`/`--trend-light` per theme; 24 px columns,
  2 px gap, rounded data end; tooltip on hover and focus), a legend, and "Numbers per review" as a
  table. The note says it shows what each review found (Insights keeps unverified issues open).
- Checked in light, dark and 390 px by `e2e/duplicates.spec.ts` (`health-trend*.png`).

## Code tour (28 October 2026; ADD-A7)

- Insights has a third view, "Code tour" (`?tab=insights&view=tour`): "What it is made of", "Its
  parts" (table: part, files, lines, uses, used by; scrolls on narrow screens), "Start reading
  here", "Entry points", "Handle with care", "Documents in the upload". The subtitle says every
  item names its files and nothing is written by AI. Before a review: "No review yet".
- Checked in light, dark and 390 px by `e2e/tour.spec.ts` (`tour*.png`).

## First journey

Projects → New source → ZIP upload or Local folder instructions → scope review → Scan → progress/coverage → overview/issues → evidence. Local folder instructions explain how the local runner captures and uploads bytes; no misleading text field that promises remote laptop access.

## Screens

| Screen | Required content and actions |
|---|---|
| Projects | Owner, last snapshot/scan, capability status, real issue/coverage counts |
| Add source | Modes, limits, validation errors, privacy/egress explanation and retry |
| Scope review | Submitted/captured files, exclusions/reasons, languages/versions, unsupported formats |
| Scan progress | Stage/engine states, completed/remaining scope, failures, cancellation |
| Repository overview | Modules, technologies, entry points, inventory, analysis-level limitations |
| Issues | Filter by category/severity/evidence/engine/file/owner/status and new/baseline |
| Issue detail | Source span, triggering conditions, evidence, impact, rule/version, recommendation |
| Architecture | Bounded graph, relationship provenance, source navigation and table equivalent |
| AI investigation | Question, cited answer, uncertainty, budget/provider availability |
| Fix workbench | Original/suggested diff, scope, validation checks and patch download |
| Policies/operations | Enabled rules/versions, exceptions, budgets, runners and failures |

Navigation and buttons must correspond to available phases. A disabled future capability explains why; do not show fabricated charts or active buttons with no backend.

## Display rules

Each review names the upload it reviewed (file name and date); the exact snapshot fingerprint is always available under Technical details, and optional Git metadata supplements it. Display counts with meaningful denominators. Distinguish pending/failed/excluded/unsupported/unreviewed from clean. Severity and evidence confidence are separate. Risk acceptance/suppression is not a fix. Never show a secret value or absolute host path in a source snippet/error.

Use accessible labels, keyboard/focus behavior, semantic tables, color-independent status indicators, responsive layout and reasonable contrast. Provide source/diff line navigation without arbitrary HTML. Large file/results lists are virtualized or paginated; graph neighborhoods are bounded.

## E2E acceptance examples

Upload a valid mixed-language fixture and drill from an issue to its exact snapshot line. Reject a traversal archive with an understandable message. Simulate an engine crash and keep completed results while displaying incomplete coverage. Switch snapshots without retaining stale graph/source data. Cancel a scan and see an honest terminal state. Open the app without an AI key and still use the deterministic workflow.

