# P13 evaluation protocol — the pilot's labelled pull requests

Purpose: measure the SAP Commerce pull request reviewer on the pilot's real history before any
accuracy claim is made (P13 plan §6, acceptance targets). This page tells the pilot team what to
provide, in what form, and how refactorX will use and protect it. Prepared 26 November 2026; the
pilot repository will be provided later (owner decision 1).

## What to provide

1. **Repository access.**
   - Read access to the pilot SAP Commerce repository on Azure DevOps (Services or Server) or
     GitHub, through the connection described in ADR 0028.
   - No write access is needed for the evaluation.
2. **20–50 merged pull requests from the last 12–24 months.** A mix of:
   - **Changes that broke something or needed rework.** A production incident, a hotfix, a
     reverted PR, a defect found in testing (at least 10 if possible). These measure whether
     the reviewer would have warned.
   - **Ordinary changes that went well.** These measure noise and false alarms.
   - **Coverage of the SAP areas that matter:**
     - type system (items.xml);
     - Spring bean overrides;
     - business processes (order, fulfilment, returns);
     - OCC/API and the composable storefront;
     - integrations (ERP, CPI, outbound sync);
     - search (Solr);
     - promotions and pricing;
     - ImpEx data;
     - cron jobs;
     - configuration.
3. **For each pull request:**
   - the linked user stories with their acceptance criteria (Azure Boards or Jira, as written);
   - for the "broke something" ones: what broke, in plain words, and which business process,
     integration or user flow was affected.
4. **The team's business flows.** A first list is enough; refactorX will suggest one from the code:
   - names of the flows that matter (for example checkout, order export to ERP, returns,
     B2B approval);
   - their owners;
   - how critical each one is.
5. **An SAP Commerce expert's time** to review the risk weights and the coding-standards list
   (owner decision 8).

## Labelling format

One YAML file per pull request in a folder the team shares with refactorX. It is stored with the
evaluation results, not in the product database:

```yaml
pull_request: 1234                 # id in Azure DevOps or GitHub
repository: shop-commerce
merged_commit: 9f2c…               # optional; read from the PR otherwise
outcome: broke                     # broke | rework | fine
what_broke: "Orders stopped reaching SAP S/4 after the order-process change"
affected_flows: [order-export-erp] # names from the business-flow list
stories:
  - id: AB#4711                    # or JIRA-123
    criteria:
      - text: "Given a B2B order above the limit, when it is placed, then it waits for approval"
        human_verdict: shown       # shown | partly | not_shown | contradicted | not_checkable
        note: "Approval node added in b2b-order-process.xml"
standards_issues:                  # optional: problems a senior reviewer would have raised
  - path: core/src/.../OrderExportService.java
    line: 120
    issue: "modelService.save inside a loop"
```

Labels come from people who know the change (the author's reviewer or the SAP expert), and are
written **before** they see refactorX's output.

## How each measure is computed

| Measure | Computed as | Reported with |
|---|---|---|
| Impact recall | Known affected flows that the review flagged ÷ all known affected flows (broke and rework PRs) | Count of PRs and flows; each miss with the reason (model gap, not visible, wrong weight) |
| High-risk precision | High-risk flags the expert agrees with ÷ all high-risk flags | Disagreements with reasons |
| Criterion agreement | Verifier verdicts equal to the human verdict ÷ all criteria; plus Cohen's kappa | Confusion table across the five verdicts |
| Standards recall | Labelled standards issues that the review reported ÷ labelled issues | Misses by rule family |
| Noise | Inline comments per PR; share the team marks "not useful" | Median and 90th percentile |
| Latency | PR update → status posted, at the pilot repository's size | Median and 90th percentile, repository size and hardware |
| Coverage honesty | Reviews that name at least one area the model could not see ÷ reviews | List of the most common blind spots |

Targets are agreed after the first baseline run on this set (plan §6). Results go into
`docs/validation/P13_REPORT.md` with the exact refactorX commit, engine versions and AI model.

## Data protection

- The pilot's code, stories and labels are used only to evaluate refactorX for the pilot. They
  are not used to train any model.
- They are not copied into this repository: only aggregate results and anonymised examples are
  recorded.
- AI calls during the evaluation use the pilot project's own Claude key under its AI switch
  (owner decision 4, ADR 0026). They send only the excerpts each agent asks for, with secrets
  masked first.
- Access is removed when the evaluation ends, unless the pilot continues.
