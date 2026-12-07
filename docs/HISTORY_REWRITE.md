# History rewrite of 2026-12-07 (before publication)

**What changed:** the e-mail address in the author and committer fields of the first 26 commits (all dated
2026-11-16). It was a personal address, and it was replaced with the author's GitHub no-reply address. The name
stayed the same.

**What did not change:** every tree (file content), every commit message, and every author and committer name and
date. This was checked when the history was rewritten:

- `git diff <old tip> <new tip>` was empty;
- the tip tree is identical (`deda177`);
- the commit count is the same (117);
- the date, name and subject lists matched line for line.

**Why every hash changed:** a commit's hash covers its parent's hash, so every later commit got a new hash too.
Documents written before 2026-12-07, including the evidence files, still cite the **old** short hashes. They were
left unchanged on purpose, so the evidence is not altered. Use the table below to translate them. A backup of the
original history is kept locally, outside the public repository.

| Old | New | Subject |
|---|---|---|
| `d9657ee` | `0392cf2` | Phase 0: foundation - Electron shell, secure IPC proxy, FastAPI backend lifecycle, tests |
| `939cfab` | `e8e223b` | Add .gitattributes (LF line endings) |
| `1112bac` | `f4ca7be` | WRP 1.0 JSON Schemas with local-only schema registry and tests |
| `8cf8771` | `66c148d` | Phase 1 backend: storage, projects, file grants, settings, audit, backups, jobs; OpenAPI contract export + drift test |
| `87716b9` | `c03a5db` | Phase 1 frontend shell + design system; app:// renderer protocol; Phase 2 File Intelligence engine |
| `23a95a9` | `fae1739` | Pin pyarrow 19.0.1 (parquet DLL blocked by Smart App Control in 26.x); Phase 2 project-file contracts |
| `1e9aed5` | `07a905e` | Workbook X-Ray contracts; roadmap update |
| `ada7008` | `2574d80` | Phase 2: project files API - attach, inspect as job, inspection records, change detection |
| `af1776f` | `fb31f86` | Phase 2: File Explorer UI (attach, inspect jobs, honest inspection viewer) + e2e acceptance |
| `263890c` | `f7ab17f` | Phase 3: Workbook X-Ray engine (formula parsing, R1C1 patterns, inconsistencies, dependency graph, cycles, broken refs, diff) |
| `a17b2e5` | `4a80d51` | X-Ray API record contracts; Data Intelligence contracts |
| `4250e52` | `520f1aa` | Rule Engine contracts (typed expression tree, rule kinds, results) |
| `e007a9b` | `b944f0d` | Phase 3: Workbook X-Ray API (analysis jobs, pattern check, workbook diff) |
| `d0d4393` | `cc3a1ed` | Phase 5: Rule Engine core (typed AST compiler to polars, fail-closed nulls, rule kinds, explanations, templates) |
| `38784df` | `619426f` | Phase 4: dataset loader + Data Intelligence engine (profiling, missing, duplicates, outliers, correlations, drift) |
| `5e5a855` | `2738288` | Data quality API record contracts |
| `d705c1e` | `bbc40d5` | Phase 6: WRP engine - hardened JSON/ZIP import, partial validation, package builder, reviewer instructions, verification response |
| `6e37216` | `e55b73c` | Phase 3: Workbook X-Ray UI (sheet dependency diagram, inconsistencies, pattern check, workbook diff); shared job-polling hook with cancel race fix |
| `88eae2b` | `4014ab9` | Phases 4-5: Data Intelligence API and Rule Engine API (quality jobs, dataset compare, rules CRUD, rule runs with fingerprints) |
| `f8c92c3` | `7e404d4` | Phase 6: Cross-Validation Engine (8 deterministic verification methods, dispatcher with parameter provenance, criterion-gated statuses) |
| `5698372` | `17b021b` | Desktop: pattern-based main-only routes (export content download), binary download in BackendManager |
| `db393c1` | `6106121` | Phases 4-5: Data Studio (quality analysis, charts, dataset drift) and Rule Builder (visual condition builder, templates, runs) |
| `0f41a5e` | `5bb27b0` | Bridge: files.saveExport - native Save dialog in main, binary download, renderer never sees bytes or paths |
| `fb5f985` | `7f9d36d` | Docs: record that frontend API types are still hand-mirrored (ADR-006 amendment) |
| `9b7388a` | `a1f93d7` | Phase 6: review storage (append-only tables), method catalogue, export preview/job/download |
| `ca20588` | `f4ce78a` | Phase 6: Review Center UI (export with preview + confirmation, import, side-by-side findings, verification detail, decisions, verification response, history) |
| `06c7f7d` | `d10d020` | Phase 6: review import, findings, verification jobs, decisions, verification response, history (backend) |
| `472c51d` | `611db00` | Phase 10: Scheduling engine (CP-SAT, hard rules, capacity-proportional fairness, infeasibility core, independent validation, scenarios, resilience) |
| `c28370a` | `440b0e7` | Phase 10: Scheduling API - models CRUD, solve jobs (baseline, scenarios, resilience), append-only runs, precheck, evaluate |
| `b863de7` | `e4e33a3` | Phase 10: Scheduling Lab UI - model editor (staff, shifts, demand, rules, fairness, scenarios), pre-check, solve jobs, run view (status, conflicts, risks, fairness, grid, scenarios, resilience) |
| `82bfe63` | `0e8e25a` | Docs: recovery report, roadmap/changelog brought up to date, ADR-008 (scheduling); Scheduling Lab e2e test |
| `33e0119` | `0d7eb3a` | Fix: keep stdout to the single JSON ready line (OR-Tools prints DLL loads on import); test that solve controls reach the request |
| `46eecbb` | `20c886a` | Scheduling: deterministic interleaved-portfolio fallback when the fairness search finds nothing (large rosters), wall-clock watchdog, portfolio resilience checks |
| `701ca70` | `068deb2` | Docs: scale measurements, post-implementation defects, final verification in recovery report |
| `47efc4c` | `e040dab` | Scheduling milestone: large-scale fairness, Excel import/export, integration, Claude exchange, offline verification |
| `92840f7` | `c754880` | Checkpoint: audit of the P1-P6 milestone (47efc4c) |
| `d1e4b54` | `1ba05a7` | Docs: correct the audited backend test-function count (114) |
| `09025f3` | `cf8eb47` | Shared results index: one result contract for all analytical modules |
| `c2c08f4` | `5655371` | Docs: brief for parallel module workers |
| `ee30ac4` | `f4ec4e2` | Backup restore: restore as a new project or under the original id, verified and safe |
| `e6df97f` | `e7477ce` | Generated API types: OpenAPI -> TypeScript with compile-time contract checks |
| `83554ec` | `4b89e48` | WIP: graph intelligence engine and contracts |
| `d96cb1a` | `284e422` | WIP: graph service, API and tests |
| `693b277` | `56dc80a` | WIP: optimization engine core |
| `9caabf7` | `ea51853` | WIP: statistics engine, service, router |
| `47ba86c` | `4733f10` | WIP: statistics API tests, openapi |
| `9f1f099` | `41fba5a` | Document importers: TXT, Markdown, XML, DOCX and best-effort PDF inspection |
| `6f79b4d` | `0982b65` | WIP: Graph Studio frontend and tests |
| `889254b` | `52ac85f` | WIP: optimization service, API, templates, tests |
| `9e01353` | `6058172` | WIP: remove stray file |
| `a44bb5d` | `aedbaf8` | WIP: Statistics Lab frontend |
| `000bf8f` | `be4b220` | Graph Studio (graph_intelligence): graphs from workbooks, edge lists and scheduling models |
| `04c4d97` | `1de284e` | Portable Windows build: Electron + bundled Python runtime, verified end to end |
| `da22ccb` | `b8c2763` | Statistics Lab (Engine 05): statistical analysis module with results-index provenance |
| `60cd0e7` | `2733909` | Graph Studio: metadata-only build endpoint so the page never downloads whole graphs |
| `492e8e2` | `41535d9` | Statistics: sanitise every metric key; envelope and capability tests |
| `0980853` | `925fc05` | Compare reviews: pair the findings of two alternative analyses |
| `685f070` | `56a6b26` | Merge branch 'refs/heads/worktree-agent-a987f0dbcda5ed06f' into milestone-excel-fairness |
| `41381b9` | `ab62bed` | Merge follow-up: regenerate OpenAPI and API types for Graph Studio |
| `ec2a776` | `02a895c` | Merge Statistics Lab (13 analysis types with assumption checks, provenance and charts) |
| `a0ca548` | `8553d13` | Bridge: files.saveReport(projectId, reportId, format) for Report Studio |
| `b7fead3` | `57bc65f` | Optimization Lab: page, templates UI, results view, e2e, benchmark and doc |
| `680c39e` | `519c145` | Optimization Lab e2e: exact match for the status label |
| `6a35891` | `b37b779` | Add Simulation Lab module (engine simulation, phase 8) |
| `504fa2f` | `1a1a304` | Workbook intelligence: resolve INDIRECT/OFFSET and defined names where safe |
| `e101199` | `137063a` | Optimization: SCIP routing only for large all-binary models; doc notes |
| `ad57c11` | `bff81cc` | Merge Simulation Lab (parametric Monte Carlo, staffing absences, queues) |
| `a12ab94` | `ed19b54` | Merge Optimization Lab (LP/MIP/CP with honest statuses and independent checks) |
| `4918580` | `8f17dd3` | Dynamic references: cheap pre-filter (2.6 s -> 0.8 s on 137k formulas) and documentation |
| `cd74685` | `87fa6cc` | Project risk register: risks from every module with evidence and coverage, no probabilities |
| `c3a418d` | `a39d474` | Shared analytical case model: versioned reference sets with pinned fingerprints |
| `44651cf` | `24e1df8` | Production CSP: drop the dev server's HMR socket from connect-src at build time |
| `f304cfe` | `dc38c28` | Model Studio backend: workflows, runs, templates (WIP) |
| `48a2083` | `ca4104a` | Report Studio: report definitions, epistemic rendering in 7 formats, preview and Save as |
| `7053c35` | `3552ab4` | Comparison Studio: unified comparisons with results-index storage |
| `7cc43ac` | `bd581df` | E2E: Workbook X-Ray and Data Studio workflows against the real backend |
| `8dec26b` | `3a9089d` | Merge Report Studio (report definitions, 7 formats from one resolved model, epistemic separation) |
| `91483ed` | `9c994f0` | E2E: Rule Builder - create a unique-key rule, run it, see its violations |
| `94d0886` | `f6397e4` | Merge Comparison Studio (results, datasets, workbooks cell-level, schedules, reviews; stored in the results index) |
| `a4f146e` | `202a14f` | E2E: Review Center - export package, import a synthetic WRP response, verify findings |
| `30a9e59` | `a4c4ce4` | E2E: Projects (risk register, coverage, cases v1/v2) and Dashboard/Settings |
| `8a66cc0` | `dd7e8ad` | Merge e2e specs: Workbook X-Ray, Data Studio, Rule Builder, Review Center, Projects (risks, cases), Settings/Dashboard |
| `f02c693` | `1345373` | Model Studio: workflow editor, runs, templates, frontend page and e2e |
| `71f39ab` | `85e9374` | Reports: do not claim byte-determinism; include the engine version in the rendering fingerprint |
| `4048489` | `f6886e4` | Merge Model Studio (versioned multi-engine workflows, runs as jobs, templates) |
| `7dbce7e` | `45a24e4` | Backend starts without OR-Tools: solves are refused with the reason (503 solver_unavailable) |
| `ec03ffc` | `f83ddc4` | Docs: final completion report, test campaign results, updated README, ROADMAP, ARCHITECTURE, CHANGELOG, TESTING |
| `9ba51f8` | `96ae0b1` | Docs: real offline run of the final code (0 non-loopback connections; same results as online) |
| `3a305e8` | `ba18d4d` | OR-Tools 9.14.6206 (protobuf 6.31.1): loads under Smart App Control; solver status in system info |
| `5604e64` | `42013cc` | Product audit of all 16 sections (Part 13): header titles never truncate; document formats named |
| `6391dab` | `b65f086` | Per-user script installer: verify SHA256SUMS, copy to %LOCALAPPDATA%\Programs, Start Menu shortcut, exact uninstall |
| `699d5d3` | `dd6443e` | Optimization: HiGHS (SciPy) as a local LP/MIP fallback when OR-Tools cannot load; solver status lists both |
| `4384616` | `d375ad7` | Docs: OR-Tools/Smart App Control diagnostic (evidence, 66 failures by test, signing requirements and costs, HiGHS fallback, independent Windows run not verified); packaging corrections |
| `d76d964` | `56de379` | Docs: OR-Tools 9.14 loads, HiGHS fallback, signing and independent-environment risks |
| `9cf1f98` | `43657d1` | Docs: final campaign on d76d964 (backend 1169/1 skipped/0 failed, e2e 18/18); open items: signing, independent Windows run, offline rerun |
| `2f63419` | `f67690c` | README: installer and signing status |
| `72801c7` | `043154e` | Diagnostic: Code Integrity names only abseil_dll.dll (dependents failed with it); HiGHS determinism measured on a larger model |
| `3a69696` | `7d720ca` | Offline harness: resolve a relative -OutDir before the suites change directory |
| `f498dc0` | `b6065e9` | Docs: final offline run on 3a69696 passed (all suites, 0 non-loopback connections, no Code Integrity blocks) |
| `d9e76ae` | `51a4539` | Release audit: P0-P12 requirement check, implemented vs not independently verified vs release prerequisites; offline evidence manifest; docs synchronised |
| `fbea748` | `091716a` | Optimization Lab complete: HiGHS all-different and first-feasible, capacity planning, trade-off curve, exact aggregate rule mapping |
| `f56f210` | `2dca277` | Regenerated API contract checks for the optimization changes |
| `9eedbb3` | `60341a1` | Graph Studio: resolved dynamic references, structured references, staleness, process and entity graphs |
| `28ef0bd` | `e773efa` | Comparison Studio: findings diff, graphs and models kinds, date ranges, row alignment; Graph and Comparison available |
| `2de9de1` | `dbef518` | Review Protocol: results and pinned case versions in packages, result-text pseudonymisation, result_metric_check and optimization_scenario, proposals saved as new models |
| `4ad3e60` | `f421ce7` | Schedule import: separate absence registers (person, from, to, kind) with every skipped row reported |
| `ab63f9e` | `3f81430` | Cross-domain synthetic scenarios and real-workbook regression script (temp copy, counts-only evidence) |
| `d471b86` | `5bfe5eb` | Release prep: pre-migration database copies on upgrade, licence inventory, reproducible-build check, Inno Setup definition (not built), install/upgrade docs |
| `595d6ce` | `07a3315` | Docs: workbook intelligence and testing breadth in MODULE_COMPLETION, TESTING, ROADMAP, CHANGELOG |
| `7ff92c4` | `4f1426a` | Pre-migration copy: unique temporary names, first rename wins (concurrent opens); licence inventory names vendored native libraries |
| `5fa8ac0` | `91d266b` | result_metric_check is no longer suggested for risk and improvement findings; registry test follows review_protocol to available |
| `0dd44a8` | `bae5632` | Final campaign on 5fa8ac0: completion report with every remaining limitation, release audit, TESTING, ROADMAP, README; final real-workbook regression evidence |
| `f4d087f` | `a9c7ed4` | Offline rerun on 0dd44a8 passed: all suites with networking off, 0 non-loopback connections, 0 Code Integrity blocks; evidence manifest |
| `c03094b` | `8fc53c8` | Comparison Studio: run selection effects before paint so a fast user choice is never overwritten |
| `88bbbcd` | `add153f` | Release 1.0.0 (private, unsigned): per-user installer with shortcuts and Settings entry; schemas packaged |
| `4790d4a` | `4df5cae` | Check out .cmd and .bat files with CRLF line endings (cmd.exe expects them) |
| `c97e5d8` | `2fdde29` | Publication hygiene: LICENSE (all rights reserved), SECURITY, CONTRIBUTING, history scanner, SBOM |
