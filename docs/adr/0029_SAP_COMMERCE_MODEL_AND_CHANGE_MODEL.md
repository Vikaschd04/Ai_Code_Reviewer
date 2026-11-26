# ADR 0029 — SAP Commerce model v2 and the change model

Status: accepted; implemented in P13 slice S2a (26 November 2026). Plan:
[PR_REVIEW_CONNECTOR.md](../PR_REVIEW_CONNECTOR.md) §5.2 B.

Context:

- The P13 impact engine (S3) has to say which business processes, integrations, APIs and jobs a
  pull request can break.
- The P04 SAP pack mapped extensions, Spring wiring, item types, ImpEx headers and interceptors.
  Processes, integrations, OCC APIs, Solr, events and configuration were "unavailable".
- A review compares a pull request's head with its merge base. It needs to say *what changed in
  SAP terms*, not only which files changed.
- Constraints:
  - nothing in the upload is executed;
  - every relation needs file:line evidence;
  - configuration can hold credentials.

Decision:

1. **A typed SAP model** (`crp_analysis/frameworks/sap_model.py`), built from the files the pack
   already reads, plus process definition XML, `*-beans.xml` and `*.properties`.
   - Each artefact is a **fact**: kind, key, **signature**, path, line.
   - The signature is the part a change compares: an attribute's type, persistence and
     modifiers; a bean's class and parent; a transition's target; a trigger's cron expression.
   - Relations are **links** between facts, beans, types and classes.
   - Kinds:
     - item types, attributes, relations and enum values;
     - beans and aliases;
     - processes, steps and transitions;
     - jobs, cron jobs and triggers;
     - events and listeners (and publishers);
     - OCC and storefront endpoints, data and DTO fields;
     - integration objects, items, attributes, outbound channels and streams;
     - Solr indexed types and properties;
     - configuration keys.
2. **Configuration values are never stored.**
   - A key's signature is a 16-hex SHA-256 prefix of its value, so changes are detected.
   - Keys that look like secrets (password, secret, token, API key, credential, private key), and
     values that are URLs with a user and password, are compared by presence only.
   - Graph evidence for `.properties` lines is left empty.
3. **Graph.**
   - Links become graph edges with the pack's usual classification:
     - *resolved*: in the upload;
     - *declared*: SAP platform or outside the upload.
   - A fact becomes a component only when a link references it, so the graph does not grow with
     every attribute.
   - Pack adapter id: `crp-pack-sap-commerce-v2`.
   - The P04 file-level `runs_bean` edge from ImpEx is replaced by the more precise job → bean
     edge.
4. **Storage.** The model's facts are stored with the graph build (`diagnostics.sap_model`, at
   most 60,000 facts, with a note when cut). No migration is needed.
5. **The change model.**
   - `diff_models(base, head)` compares facts by id and signature: added, removed or changed,
     removals first.
   - A review stores the list in `changes.sap` (at most 500 items) and a brief in
     `result.sap_changes`: count, counts per area, first ten labels.
   - The summary comment (GitHub and Azure DevOps) and the review page show them in plain
     language, for example "Item attribute Order.deliveryInstructions removed".
   - Areas are ordered by removals, then changes. The order never depends on stored JSON.
6. **Coverage is stated.**
   - The pack reports a state per area: processes, jobs, integrations, APIs (partial: paths built
     from constants stay unresolved), events, search and configuration.
   - An area with nothing found says "none found in this upload".
   - CMS, promotions and the composable storefront are "not mapped yet (S2b)".

Alternatives considered:

- **Diffing graph edges instead of a model:** edges lack the compared detail (attribute types,
  cron expressions) and depend on what links exist. Rejected.
- **Storing configuration values encrypted:** not needed to detect a change, and it would make
  refactorX a store of customer secrets. Rejected.
- **Running the SAP platform to read its type system:** needs a licensed distribution and an
  isolated build (P09 Tier 2). Out of scope; source-level reading is stated as such.

Consequences:

- Reviews of SAP Commerce projects name the SAP changes even before the impact engine (S3)
  exists. S3 traverses the same links.
- Java reading is lexical:
  - literal request-mapping paths only;
  - literal process names in `createProcess` / `startProcess`;
  - configuration keys with a dot read through `getString` / `getInt` / `Config` / `@Value`.

  Reflection and dynamic names are invisible. The impact engine will report them as "not
  visible".
- Evidence: `packages/analysis/tests/test_sap_model.py` (synthetic `sap-commerce-flows` fixture)
  and `services/worker/tests/test_p13_azure_devops.py::test_a_pull_request_reports_its_sap_commerce_changes`.
  The SME review of mappings and of what counts as a breaking change is still open (owner
  decision 8).
