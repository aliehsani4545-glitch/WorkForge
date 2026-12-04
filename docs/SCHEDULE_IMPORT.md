# Importing a schedule from Excel

Scheduling Lab → **Import from Excel** turns an existing schedule workbook (.xlsx / .xlsm attached to the project) into a scheduling model. The import is offline and deterministic, and it uses no AI.

## Guarantees

- **The workbook is only read.** It is opened read-only by openpyxl, macros are never loaded or run, and formulas are never recalculated. The SHA-256 hash is checked before and after every proposal and apply. The apply result reports `original_unchanged`, and a test asserts it.
- **Nothing is applied silently.** WorkForge only *suggests* meanings. The client sends **decisions** only, never cell data. The server re-reads the file and refuses the import (`422 schedule_import_incomplete`) if any of these is true:
  - a distinct value has no decision;
  - a value marked uncertain is not confirmed;
  - shift times are not confirmed;
  - the meaning of empty cells is not confirmed;
  - the start date of a day-number grid is missing or not confirmed;
  - no value maps to a shift.
- **A stale file is refused.** If the file changed since the proposal (hash mismatch, or a different set or count of values), the import is refused with `file_changed`.
- **Unknown stays unknown.** A formula cell with no cached result becomes *unknown*: no shift, no absence, never a day off. An empty cell is a day off only if the user confirms that. Otherwise the user can choose "unknown".
- **Provenance and audit.** Every apply writes its provenance in two places. One is the created model's read-only `source` field, kept on every update; a client cannot set or clear it (`422`). The other is the import record (`schedule_imports`, migration v8). The provenance covers the file, its hash, the sheet, the range, the layout, the empty-cell assumption, whether demand was derived, and every decision. Both steps are audited (`schedule_import.proposed`, `schedule_import.applied`).
- **Detaching the workbook.** Detaching removes the import record. The model and its `source` provenance are kept.

## Steps

1. **Find schedules** (a job, `POST /projects/{p}/files/{f}/schedule-import`). Every worksheet is scanned. This includes hidden sheets, which the proposal labels as hidden. The scan covers up to 5,000 rows × 400 columns per sheet. It returns up to 12 ranked candidates, each with evidence, uncertainties, its people and its distinct values with suggestions.
2. **Map** in the UI:
   - pick a candidate;
   - decide each value (shift / absence / day off / ignore) and link shift values to shifts with times;
   - confirm the uncertain items;
   - choose which people to include;
   - optionally derive demand.
   - "Create model" stays disabled, with a list of what is still unresolved, until everything is decided.
3. **Apply** (`POST /projects/{p}/schedule-imports/{id}/apply`). This creates a normal scheduling model, which the Lab then opens.

## Layouts detected

| Layout | Recognised by |
|---|---|
| Days as rows (`days_rows`) | A column with ≥ 7 strictly increasing dates. Steps of up to 21 days are allowed, so missing holiday weeks don't split it, and so are separator rows. Person labels come from the row within 8 rows above with the most distinct labels (day rows excluded), and the person columns carry the values |
| People as rows (`people_rows`) | The same detector on the transposed sheet: a row of dates or day numbers 1..N, with labels in a column to the left |
| Day numbers 1..N | Consecutive integers starting at 1. The start date must be given and confirmed. A date or "Month YYYY" text in the top rows (including merged headings) is shown only as a hint |
| One row per day and person (`long_list`) | A header row, then a date column with repeated dates, a person column, and a value column |

**Formula copies rank below their source.** Each candidate counts its formula cells. A grid that is mostly formulas is computed from another sheet: it gets a lower confidence and an uncertainty that names this, and it cannot be written back. In the measured real workbook, two 100 %-formula copies of the schedule now rank below the literal source sheet.

Columns or rows that are **not** treated as people are listed in the candidate's uncertainties:

- weekday names;
- mostly numbers (totals, hours);
- cells that name the people (position or post columns);
- no label;
- values that share little vocabulary with the other people (comments).

## What the model contains

- **Employees.** Generated ids (`e001`…); the label is kept as the name. FTE defaults to 1, with no qualifications.
- **Baseline.** One assignment per shift cell.
- **Absences.** Day ranges. Consecutive absence days are merged, also across days that are not in the source (for example weekends in a weekday-only schedule); the report says how many times this happened.
- **Horizon.** First to last date. Days inside the span that the source does not contain get no data and no derived demand, and the report counts them.
- **Empty cells.** Confirmation is asked only when people chosen for import have empty cells.
- **Demand.** Only if *derive demand* is chosen: the observed minimum and maximum staff per shift and weekday. It is restricted to the days present in the source (a test removes a whole week and checks that the week gets no demand), and labelled as describing what was planned, not what is required.
- **Rules and fairness.** Defaults, with a warning to review them before solving.

Limits: a model holds at most 371 days, 500 people, 24 shifts and 200 absence periods per person. Imports beyond these are refused with an explanation, never truncated.

## Value suggestions

Suggestions come from a small, explicit vocabulary in Swedish and English, in `engines/schedule_import/values.py`:

- **Time ranges** (`07-15:30`, `D 07:00-15:30`, `0700-1530`) are suggested as shifts with those times, at confidence 0.9.
- **Absence words, day-off words and shift words** get confidences between 0.4 and 0.85.
- **Anything else** is `unknown` with confidence 0.

Every suggestion below 0.9 must be confirmed. The same applies to a value that equals a person's label, because the cells may name people rather than shifts.

## Measured on a real workbook

A read-only scan of a temporary copy of a real 24-sheet .xlsm scheduling workbook took **8.8 s**. Only counts and hashes were inspected, never cell text. The workbook is not stored in the repository.

- The scan found 4 candidates. The best is now the literal source sheet of the schedule: days as rows, 250 weekday dates over a 348-day span, 20 people (plus 2 empty columns suggested for exclusion), 7 distinct values. The day-schedule sheet is a 100 %-formula copy of it and ranks lower.
- **All 7 values were suggested as `unknown`**, because the workbook uses its own codes. The user must map each one, which is the intended behaviour, not a failure.
- A full apply on the same copy took **1.0 s**. It used placeholder decisions (the two most frequent values as shifts, the third as absence, the rest as day off; empty = unknown) and derived demand. The result: 20 employees, a 348-day horizon (250 days in the source, 98 not), 2,928 baseline shifts, 732 absence days, at most 38 absence periods per person, and 10 derived demand rows.
- The file hash was unchanged after both steps.

## Separate absence registers (2026-12-04)

An absence register is a sheet in the same workbook with one row per absence: person, from date, an optional to
date and an optional kind. The user names the sheet, the heading row and the columns, can restrict the kinds,
and must confirm the mapping. The apply step reads the register from the same verified file (cached values only;
macros are never loaded):

- A row is used only when its person matches **exactly one** imported person. The match uses the grid label or the
  name override, ignoring case and extra spaces.
- Both dates must be real dates (Excel dates or ISO text). A formula date without a saved result is *unknown* and
  is skipped.
- Each skip is counted in the report with sheet row numbers: unknown or ambiguous people, missing person, invalid
  or unknown dates, `from` after `to`, other kinds, and absences entirely outside the imported period. An absence
  that overlaps the period is clipped to it, and the clipping is counted.
- Register days are joined with the grid's absence codes. A day that is an absence in the register but a shift in
  the grid keeps both and is reported, so the validator flags it; neither is dropped.

Tests: `test_separate_absence_register_is_imported_and_every_skip_is_reported`,
`test_absence_register_needs_confirmation_and_known_columns`, `ScheduleImport.test.tsx` (request building).

## Not supported (yet)

- **Grids of positions × days with people in the cells.** These are detected only to *exclude* such columns from the person list.
- **Several values in one cell** (for example `D/N`).
- **Two rows per person.**
- **Person labels merged across columns.** Only the first column of the merge carries the label.
- **Grids larger than the scanned area.** The candidate says when a sheet was truncated.
- **Per-person FTE, qualifications and teams.** These are not read from the workbook; set them in the editor after import.
