# ADR 0030 — Business impact of SAP Commerce changes (impact and risk engine)

Status: accepted; implemented in P13 slice S3a (26 November 2026). Plan:
[PR_REVIEW_CONNECTOR.md](../PR_REVIEW_CONNECTOR.md) §5.2 D. Builds on ADR 0029 (SAP model and
change model).

Context:

- The owner's requirement: "assess the potential impacts on existing functionality to identify
  any risk of breaking dependent business process, integration, or user flow".
- S2a names what a pull request changes in SAP terms and links SAP artefacts in the dependency
  graph. Reviewers still have to work out which business flows those changes reach.
- The answer must be traceable and honest:
  - every claim has an evidence chain;
  - a probable over-reach is labelled;
  - "nothing found" is never "safe".

Decision:

1. **A deterministic engine** (`crp_analysis/impact/sap_impact.py`), no AI.
   - Starting points:
     - each change of the change model (the changed artefact, and what owns it: an attribute's
       item type, a step's process, a property's indexed type, a trigger's cron job);
     - the classes of changed Java files.
   - It walks the **head's** graph backwards ("who depends on this?"):
     - at most 8 hops and 20,000 visits;
     - a class and its file count as one place;
     - module dependencies, extension loading and ImpEx data imports are not followed (too
       broad).
2. **Business anchors and suggested flows.** Anchors are business processes, OCC and storefront
   endpoints, integration objects with their channels and sync streams, scheduled jobs and Solr
   indexed types. They are grouped into suggested flows:
   - a process;
   - an integration object (channels and streams join it);
   - a controller's endpoints;
   - a job (its cron jobs join it);
   - an indexed type.

   A changed or removed anchor is itself an impact, even when the head no longer has it. A team's
   own flow catalog (`.refactorx/flows.yml`, owners, criticality) comes in S3b.
3. **Risk** (high, medium, low).
   - It starts from the strongest change reaching the flow. Provisional weights (5 = can break a
     flow outright):
     - process edits, removed or retyped item attributes, removed endpoints or DTO fields, and
       integration changes weigh most;
     - bean and alias changes, relations, and changed endpoints come next;
     - code changes in a class on the path weigh 3;
     - Solr, jobs, schedules, events and configuration weigh least.
   - Distance lowers it: × 1 up to 3 hops, × 0.8 up to 5, × 0.6 beyond.
   - Each new high or critical problem in a file on the path adds 0.5, up to 1.5.
   - High ≥ 4.5, medium ≥ 2.5.
   - The weights are labelled provisional everywhere until the SAP expert reviews them (owner
     decision 8). They do not drive a merge gate.
4. **Confidence.**
   - *Direct*: every hop is an SAP configuration relation (process, Spring, ImpEx, items, beans,
     endpoint mapping).
   - *Inferred*: a hop is a code reference (imports, references, inheritance), which can
     over-reach.
   - The strongest path is kept. On a tie, a direct one wins.
5. **Never "safe".**
   - Changes that reach no flow are listed.
   - The report says what the source model cannot see: callers through generated model classes,
     configuration keys built at runtime or overridden per environment, Java files without
     classes in the map.
6. **Where it shows.**
   - Stored on the review (`changes.impact`; brief in `result.impact`).
   - The summary comment on GitHub and Azure DevOps: "Business impact (provisional weights): 2
     high", one line per flow.
   - A review-page card with risk, cause, how it was found and the collapsed evidence chain
     (file:line per hop).

Alternatives considered:

- **AI-only impact analysis:** not reproducible, and its claims need the same evidence chain
  anyway. Rejected as the base. An AI explanation of a flow's chain may come later, labelled.
- **Forward traversal ("what does the change call?"):** answers a different question (the
  change's dependencies, not its dependants). Rejected for impact; used only to group anchors.
- **A single risk number for the whole pull request:** hides which flow is at risk. Rejected:
  risk is per flow.

Consequences:

- The impact depends on the graph's coverage. Reflection, dynamic bean lookups and generated
  model classes are not visible, and the report says so.
- Large repositories load the head graph once per review. Its cost is measured at the pilot's
  size in S7.
- Evidence:
  - `packages/analysis/tests/test_sap_impact.py` (fixture flows, chains with line evidence,
    code-change reach, unreached changes, removed anchors, confidence and distance, comment
    text);
  - the worker review test on Azure DevOps (impact from the stored graph);
  - the browser journey (card and chain).
- Accuracy (impact recall, high-risk precision) is measured on the pilot's labelled set
  ([P13 evaluation protocol](../validation/P13_EVALUATION_PROTOCOL.md)). Nothing is claimed
  before that.
