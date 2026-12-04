# Deep workbook structure analysis

Engine: `backend/app/engines/workbook_structure/`. API: `POST/GET /projects/{id}/files/{file_id}/structure`, run as a job and stored in `workbook_structures` (migration v7). UI: Workbook X-Ray → select a workbook → **Workbook structure**.

The analysis reads the file only. It never saves the workbook, never loads or runs VBA, and never recalculates formulas. Tests assert that the file's SHA-256 is unchanged after every analysis.

## What changed and why

The real 24-sheet scheduling workbook was inspected, and the inspection showed five problems:

- File Intelligence reported **"Tables: 24 found"** although the file contains **no** structured Excel table. Every worksheet was listed as a "table".
- It reported "no defined names", because it ignored built-in names.
- It said formulas without a cached value were "treated as empty".
- X-Ray took 116 s and reported 0 cycles on an incomplete graph.

What WorkForge now does:

- **Data sources are labelled by kind.** File Explorer's panel is now called *Data sources* and counts each kind separately, for example "24 worksheets · 0 Excel tables" (`TablesPanel.sourceSummary`).
- **Separate concepts.** Worksheets, declared Excel tables (`xl/tables/*.xml`, confidence 1.0) and **detected regions** are distinct. Each detected region has an ID (`rg:<sheet>!<range>`), type, confidence, evidence, uncertainties and alternatives. Regions below 60 % confidence are flagged for review.
- **Built-in names are counted.** Print areas, print titles and filter ranges are read from `xl/workbook.xml` as built-in names.
- **Missing caches are unknown values.** They are never treated as empty or zero, and the analysis quantifies their downstream impact.
- **Circular references are claimed only after verification.** A cycle is reported only after it is verified on the cell graph. Sheets that read each other are reported separately as a potential risk, and are not called a circular reference.

## Pipeline

| Step | Module | Method |
|---|---|---|
| Package inventory | `package.py` | Zip parts and `workbook.xml` are read with the standard library. Counts tables, charts, non-empty drawings, pivots, slicers, VBA, external links, controls, merged ranges, validations, conditional formats, protection, `fullCalcOnLoad` and built-in/user names. |
| Cells | `cells.py` | openpyxl reads formulas, plus a read-only pass for cached values. Each cell gets a state (empty / literal / formula with cache / **missing cache** / error / unresolved sheet / unsupported array formula) and a value type. |
| Formulas | `formulas.py` | One regular expression over the formula text, with strings masked. Normalises to relative R1C1, so cells with the same relative formula form one family. Function names, string contents and external references are never taken as cell references; unknown sheets are marked *unresolved*. |
| References and roles | `deps.py` | Coverage via 2-D difference arrays. Roles: input (a literal read by formulas), intermediate, output. Sheet-level dependency edges come **only** from formula references. |
| Unknown propagation | `deps.py` | Iterates to a fixpoint over the reference ranges. Counts cached formulas that depend on a value that is unknown. |
| Families and pattern breaks | `deps.py` | A pattern break is a cell whose neighbours above and below share a family the cell does not, within a run of at least 3. |
| Regions | `regions.py` | Recursive XY-cut on blank rows and columns, plus heading splits. Merged cells and validations count as occupied; declared tables replace overlapping blocks. Classification is feature-based, using header detection, column types, date/day-number/weekday header runs (Swedish and English), short-code share, key–value layout, autofilter and CF overlap, formula share, and inbound/outbound references. |
| Sheet roles | `engine.py` | Multi-label scores with evidence. Categories: dashboard, data input, configuration, reference data, calculation engine, historical records, output, reporting, documentation, hidden operational. A name hint carries weight 0.1 and is never decisive. |
| Cycles | `deps.py` | Sheet-level strongly connected components (Tarjan). Cell-level verification uses Kahn's algorithm on the full cell graph; a graph above 60 M cells is `not_analysed`, and no claim is made then. |
| Propagation paths | `deps.py` / `engine.py` | Paths from sources (input/configuration sheets, or sheets whose literals are read elsewhere and which read nothing) to sinks (dashboards/outputs/reports, or visible sheets that nothing reads). |
| Risks | `engine.py` | Each risk is a confirmed issue, potential risk or information item, with evidence, affected `{sheet, range}` locations (clickable in the UI) and a consequence. |
| Save preservation | `preservation.py` | See [EXCEL_FEATURE_PRESERVATION.md](EXCEL_FEATURE_PRESERVATION.md). |

## Results on the real workbook (temporary copy, read-only)

- **Contents:** 24 sheets (15 hidden), 136,957 formulas, 38,068 literals.
- **Missing caches:** 30,620 formulas have no cached value. 11,062 cached formulas depend on them, found in 6 propagation rounds (complete).
- **Formulas and dependencies:** 11,979 formula families; 63 cross-sheet dependency edges; 12 propagation paths.
- **Cycles:** sheet loops in a 2-sheet component and a 12-sheet component. **No cell-level circular reference** (verified).
- **Errors:** no `#REF!`, no unresolved sheets, no cached errors.
- **Regions:** 225 detected regions, 171 of them flagged for review. This is a layout-heavy workbook with many small blocks. Low confidence is reported rather than hidden.
- **Sheet roles:** 6 data input, 4 calculation engine, 11 hidden operational, 1 output, 1 documentation, 1 unclassified.
- **Risks:**
  - formulas without cached results (confirmed, 30,620);
  - hidden sheets that the visible workbook depends on (13);
  - fixed ranges that stop at the last data row (4,700 formulas);
  - volatile functions (3);
  - one large merged structure;
  - VBA present (never executed);
  - recalculate-on-open flag.

## Performance

These numbers are CPU time, measured on the development laptop. Wall time matched CPU time in uninterrupted runs. Two runs were interrupted by Windows modern standby (Kernel-Power events 506/507), which inflated their wall time.

| Stage on the real workbook | Before | After |
|---|---|---|
| Structure analysis total | 59.6 s | **39.1 s** |
| — load and parse (openpyxl ≈ 9 s, parser ≈ 11 s) | 36.5 s | 23.7 s |
| — references | 5.4 s | 4.1 s |
| — cell-level cycle verification | 10.9 s | 6.3–7.1 s |
| Save-preservation check | — | 21.5 s |
| X-Ray (existing engine, for comparison) | 116 s | unchanged |

How the parser was sped up:

- references are NamedTuples instead of frozen dataclasses;
- cell and column parsing is cached;
- each match makes one `groups()` call;
- whitespace is stripped only when present;
- strings are masked only when a formula contains quotes;
- numpy writes are batched per sheet.

A before/after comparison of the full JSON output showed it identical apart from timings.

## Tests

`backend/tests/engines/workbook_structure/` holds 20 tests, all on synthetic fixtures generated in `tmp_path`. They cover:

- the parser;
- multiple regions on one sheet, and worksheets not reported as tables;
- declared tables;
- a dashboard with a merged title and a chart, with a deliberately misleading sheet name;
- missing caches and their downstream impact;
- broken references;
- a sheet loop that is not a cell cycle;
- a real cell cycle;
- a repeated pattern with a break;
- hidden and very hidden operational sheets with propagation paths;
- volatile functions and built-in names;
- XLSM macro inventory;
- unsupported package parts;
- an empty workbook;
- a 20,000-formula sheet;
- four save-preservation cases.

`backend/tests/test_structure_api.py` covers the job, the stored record, preservation, cascade on detach and non-workbook rejection. `frontend/src/pages/workbook-xray/StructureView.test.tsx` covers the views, risk-to-range focus and the source summary label.

The uploaded original workbook is not used by any test and is not in the repository.

## Limitations

- Defined names and `INDIRECT`/`OFFSET` targets are resolved only from literal inputs (see below). Structured
  references (`Table1[Col]`) are resolved by Workbook X-Ray and Graph Studio from the declared tables; the
  structure analysis itself lists them. External workbooks are not resolved. Everything unresolved is counted
  and listed with its reason, never guessed.
- **Macro dependencies are not analysed.** WorkForge records that `xl/vbaProject.bin` exists and its size. It never
  loads, parses or runs VBA, so it cannot tell which cells or sheets a macro reads or writes. Sheets that no
  formula reads are reported as possibly macro-used, never as unused.
- Region detection is heuristic. Layout-heavy sheets produce many low-confidence regions that need review.
- Values that are missing because of a missing cache are not recalculated. WorkForge explains why, and the user can recalculate a copy in Excel or LibreOffice.
- Styles are used only as weak evidence (bold headings, fills). Chart contents are counted, not analysed.
- File Intelligence previews still show missing-cache values as null (missing). Their diagnostic now states that this means *unknown*, not empty or zero.

## Dynamic references and defined names (2026-12-02)

`dynamic.py` resolves `INDIRECT` and `OFFSET` targets and user defined names statically, and only when every input is a literal:

- string and number constants, joined with `&`;
- cells that hold a typed literal value;
- names whose definition is a plain range.

A cell holding a formula is never followed, even when Excel cached a value for it. That case is reported as `input_is_formula`. Everything else also stays unresolved with a reason: `r1c1_style`, `computed_argument`, `unknown_sheet`, `non_integer_offset`, `target_out_of_bounds` and others.

Relationships found this way are reported under `dynamic_references.additional_sheet_edges`, with their own evidence class (`dynamic_literal` or `defined_name`). They are **not** merged into `dependency_edges`, which remain exactly what the formula text states.

On the real workbook (temporary read-only copy, SHA-256 unchanged after the run), it found no `INDIRECT`/`OFFSET` calls and no user defined names, so nothing was resolved or added. The pass took 0.8 s of a 34 s analysis.
