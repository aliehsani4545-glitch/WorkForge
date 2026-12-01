# Exporting a schedule to Excel

Scheduling Lab → run results → **Export to Excel**. The export is offline and deterministic, and it uses no AI.

## Guarantees

- **Always a new file.** Exports are written atomically into the project's `exports` folder as `SCX-<date>-<id>.xlsx|.xlsm`. An original workbook is never opened for writing. Its SHA-256 hash is checked before and after every write-back, and the record states `original_unchanged`.
- **Saving goes through the desktop main process.** The bytes are served by a route that only the desktop main process may call (`…/scheduling/exports/{id}/content`, blocked for the renderer by `ipc-validation.ts`, with a test). The main process saves them through a native Save dialog. The renderer never sees the bytes or the path. The content route re-checks the stored file's hash.
- **Every written file is checked twice before it is stored.** First it is reopened and each planned cell is read back. Second, an **independent** check reads the file with the schedule *importer*: the importer detects the grid by itself, with its own date axis and person detection, decodes the schedule, and the result must equal the exported schedule. The first check uses the export's own coordinates, so only the second can catch a cell-mapping bug (a test shifts every write by one row and checks that the importer catches it). If either check fails, nothing is stored and the job fails.
- **Accepting losses is tied to what was shown.** *Accept losses* must name the blocked export whose losses were listed, for the same run, result, model and workbook hash. Otherwise it is refused (`losses_not_shown`). The written record keeps the id of the blocked export it accepted.
- **Nothing is claimed that was not measured.** The record keeps the plan, the measured preservation result, the read-back validation and any warnings. It is audited as `schedule.exported` or `schedule.export_blocked`.

## Mode 1: new workbook (always available)

WorkForge builds the workbook itself. It contains **values only: no formulas, no macros**. Text that starts with `=` is stored as text.

| Sheet | Contents |
|---|---|
| Schedule | People × days. Each cell holds a shift id, `ABS` (absent) or nothing. Weekends are shaded |
| Assignments | One row per assignment (employee id, name, team, date, weekday, shift, times, hours, weighted hours, weekend): a long table that File Intelligence, Data Intelligence and the Rule Engine can use once the saved file is attached (see [SCHEDULE_INTEGRATION.md](SCHEDULE_INTEGRATION.md)) |
| Shifts | Id, name, times, workload weight, qualifications, tags |
| Coverage | Assigned staff per day and shift, plus the run's coverage shortfalls |
| Fairness | Per-person metrics (hours, weighted load, target, deviation, weekend shifts, longest run) and the summary |
| About | Run id, problem fingerprint, result status and explanation. Also the optimisation quality exactly as the run reports it, the objective, lower bound and gap, and the counts of hard violations and shortfalls |

Validation reopens the file and checks:
- the importer independently finds the same people, dates and codes;
- the sheet list;
- every Schedule grid cell and name against the result;
- the Assignments header, row count and each row's employee, date and shift;
- that the file holds no formula cell.

## Mode 2: copy of the imported workbook (write-back)

This mode is available when the open model was imported from Excel with a grid layout. The import now stores the grid geometry and which person each employee came from. Models imported earlier must be imported again, and WorkForge says so; it never guesses.

1. **Plan.** The workbook must be unchanged since the import (same hash). Otherwise the export is refused.
   - Each employee of the result is matched to their row or column, and each day of the result to its row or column in the grid. Days are matched by date, so a run can start later than the workbook.
   - A shift is written as its workbook code. When several codes map to one shift, the most frequent one is used, and a note says so.
   - Where a shift is removed, the day-off code is written. If no value was mapped to day off, the cell is cleared, and a note says so.
   - **Absence and ignored cells are never changed.** An assignment on such a day, for example after an absence was removed in the editor, is counted as unwritable with that reason.
   - **Formula cells are never overwritten.** They are counted, and so are the changes they block.
   - Assignments that cannot be written are counted with reasons: a shift with no code, a day the workbook doesn't contain, or an employee with no row (for example someone added in a scenario). People removed in a scenario keep their cells.
2. **Measure before writing.** The openpyxl save is measured on a temporary copy. The stored structure analysis result is reused when its hash matches. If anything would be lost or changed, the export is **blocked**: no file is written, and the record lists the losses. The user can then export again with *accept losses*, and the losses stay on the record.
3. **Write a copy.** The copy is saved with the VBA project kept as opaque bytes (for .xlsm). It also asks Excel to recalculate on open (`fullCalcOnLoad`), because openpyxl does not keep cached formula results.
4. **Validate the actual file.**
   - Every changed cell is read back.
   - The copy is compared with the original cell by cell (every formula and literal value) outside the changed cells.
   - Feature counts are compared, as in [EXCEL_FEATURE_PRESERVATION.md](EXCEL_FEATURE_PRESERVATION.md).
   - The recalculation flag is reported as intended, not as a loss.
   - The importer decodes the copy independently (see Guarantees). A library-saved copy has no cached formula results, and in the measured workbook the grid's labels and dates are formulas. For those formula cells only, the check therefore uses the original's cached results. The comparison has already verified that those formulas are unchanged; the grid cells themselves are literals and are read from the copy.

## Measured on a real workbook

The workbook is a temporary copy of a real 24-sheet .xlsm. Only counts and hashes were inspected, and all files were written to a temporary directory.

- **Where the schedule lives.** The workbook's day schedule (Dagschema) and its engine sheet (Motor) are **100 % formulas** (5,000 of 5,000 grid cells), all computed from a hidden source sheet (Slutschema) that holds literal values. The import now ranks such formula copies below their source and says why. Writing into a formula copy would change nothing, so the source grid is the only meaningful write-back target.
- **Standalone workbook.** 0.5 s; 6,960 cells checked, 0 mismatches; the importer read the same 6,960 cells back with 0 mismatches.
- **Write-back into the source grid.** A test schedule changed about 8 % of the shifts.
  - Plan: 410 of 5,000 target cells to change, 732 absence cells kept, 0 formula cells, 0 unwritable assignments.
  - The pre-write check (27.8 s) **blocked** the export. The only measured loss was 8 empty-text cells that a library save does not write back. No counted feature was lost, and no formula or other value changed.
  - With the loss accepted, the copy was written and validated in about 31–40 s. All 410 cells read back correctly. **The importer decoded all 5,000 grid cells of the copy independently with 0 mismatches.** Outside them, 0 formulas and 0 values changed, the recalculation flag was set, and the VBA project was kept.
  - The original's hash was unchanged.

## Limitations

- **Formatting is not compared.** Styles, column widths, print layout and chart or shape formatting are not compared (see the preservation document). openpyxl re-serialises charts from its own model.
- **The macro may overwrite the schedule.** The source grid in the measured workbook is a hidden sheet that the workbook's own macro probably fills. WorkForge writes only the cells in the plan and never runs the macro, but running the macro later may overwrite the schedule. Every such export warns about this.
- **Cached results are recalculated by Excel.** Other programs reading the copy see empty formula results until it has been opened and saved in Excel.
- **Write-back covers grid layouts only.** It is not available for one-row-per-day-and-person lists; use the new-workbook export instead.
- **Absences are not written back.** Absence cells stay as they were; scenario absences only show up as unassigned days.
- **Every real write-back is blocked once.** On the measured workbook, a library save always drops 8 empty-text cells, so every write-back is blocked once and must be accepted.
- **Long jobs.** An export of the real workbook takes about 30–65 s, depending on whether the stored preservation result can be reused. It runs as a cancellable job.
