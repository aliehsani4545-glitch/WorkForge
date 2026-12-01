# Scheduling in the wider WorkForge platform

Scheduling is connected to the rest of WorkForge in five places. Everything runs offline and deterministically, and none of it uses AI.

| Connection | What it does | Where |
|---|---|---|
| Change impact | Shows what a proposed change does to group composition, staffing capacity, rotation frequency, fairness and the source workbook's formulas | Scheduling Lab → model → **Change impact** |
| Review Center | Scheduling runs and impact analyses become WorkForge findings. They can be included in review packages, without employee names | Review Center → internal findings and export form |
| File Intelligence / X-Ray | A workbook shows which scheduling models were imported from it, and whether it changed since the import | File Explorer → inspected workbook → **Used by scheduling** |
| Data Intelligence / Rule Engine | The new-workbook export has a long **Assignments** table. Once the user attaches the saved export, these engines can analyse it | Export → Save as… → attach in File Explorer |
| Scenarios and risk | Impact risks use the risk register format. Impact analyses take their changes from the model's saved scenarios, and a scenario solve gives the actual schedule | Scheduling Lab |

## Change impact

The impact analysis runs on a **saved scenario** of a **saved model**. The changes are the same kinds a scenario uses: add or remove an employee, an absence, a working-time (FTE) change, or a demand change. The analysis compares the model before and after the change. It never solves anything, and every number states what it is based on (`basis`).

- **Group composition** (basis: the model).
  - Team sizes, before and after.
  - For each qualification: the holders, the peak number of holders needed on one day, and a status (`ok`, `no_reserve` or `none`), before and after. These use the same thresholds as the scheduling risk register.
- **Staffing capacity** (basis: the model).
  - Required shifts.
  - Capacity: the most shifts the staff can work given availability and the shift and consecutive-day limits. This is an upper bound, not a schedule.
  - Available person-days, zero-slack cells, impossible cells and daily capacity conflicts. Each is shown in total and per shift.
- **Rotation frequency** (basis: *derived from minimum demand*).
  - Covers weekend shifts, each shift tag and each shift.
  - The figure is required assignments divided by the eligible FTE, scaled to 4 weeks. The analysis shows it as "per full-time person per 4 weeks" and as "every N weeks".
  - A solver can assign more than the minimum, and individual limits make real frequencies uneven. A scenario solve gives the actual frequencies.
- **Fairness.**
  - From demand: each person's capacity share and target workload (demand workload × share), and the target of a full-time person.
  - From a run, when the selected run was solved from exactly the saved model (same fingerprint): each person's load in that run, measured against the re-shared targets. Otherwise the analysis says the run was not used.
- **Workbook formulas** (basis: the workbook). This applies only to models imported from a grid, and only while the file still has the hash recorded at import. Otherwise the result is "not available" with the reason; WorkForge never guesses.
  - **The person block.** It is taken from the import's grid geometry: the imported person lines (rows when people are rows, columns when days are rows), across the label line and the day span.
  - **How formulas are read.** Every formula is parsed with WorkForge's own formula parser, the one the structure analysis uses. The workbook is opened read-only, and macros are never loaded.
  - **How each reference into the block is classified:**
    - *range ends at the last person line*: a person added after that line is not included;
    - *range continues past the block*;
    - *range over some people* (for example subtotals);
    - *whole column/row*: includes new lines automatically;
    - *per-person formulas*: one relative formula form, each member reading one person line;
    - *one specific person*.
  - **Indirect dependents.** Formulas that read those formulas are listed for two further levels (levels 2 and 3). The analysis notes when more levels exist.
  - **What is not traced.** References through defined names are counted per name and reported in a note. INDIRECT/OFFSET formulas are counted and not classified. Macros are never analysed, and the analysis says so.
  - **Removed people.** For a removed person, the analysis counts the formula cells that read that person's line on their own.
  - **What is not claimed.** WorkForge does not claim what Excel does when a row is inserted *inside* a range. An added person is assumed to get a line after the last person line, and the analysis says so.

Impact risks have ids starting with `RSK-IMP-…` and are always `potential_risk`, because the change has not been made. Their thresholds are fixed:
- a qualification that falls to no reserve, or to no holder;
- more cells that cannot be covered, or more zero-slack cells;
- demand above capacity, or utilisation of 95 % or more;
- a rotation frequency that rises by 10 % or more;
- run deviations under the re-shared targets above 15 % of the mean target;
- workbook ranges that end at the last person line, per-person formulas that need extending, and formulas that read a removed person's line.

API:
- `POST /projects/{p}/scheduling/models/{m}/impact` starts the analysis as a job.
- `GET /projects/{p}/scheduling/impacts?model_id=` and `GET …/impacts/{id}` read the stored records.
- Records are stored in migration v10 and removed together with their model. Each analysis is audited as `schedule.impact_analysed`.

### Measured on the real workbook (temporary copy, counts only)

The test change added one employee. The model was imported from the source grid (Slutschema, 20 people).
- **Direct dependents:**
  - Dagschema holds per-person formulas: 5,000 cells reading 20 person lines.
  - Behörigheter has 400 counting formulas whose ranges end at the last person line.
  - Motordata has one such range.
- **Indirect dependents:**
  - at level 2: Motor (27,250 cells), APT-data, Behörigheter, Balans and Veckovy;
  - at level 3: further cells on Motor, Dagschema, APT-data, Balans, APT-översikt and Behörigheter.
- **Risks raised:** `RSK-IMP-WB-RANGE` and `RSK-IMP-WB-FAMILY`.
- **Removing an employee** found 250 formula cells reading that person's line and raised `RSK-IMP-WB-REMOVED`.
- **Speed:** 136,957 formulas were scanned. The rerun on the final code took 20.4 s for the addition and 18.5 s for the removal; earlier runs took up to about 22 s. Output: counts and sheet names only.
- **The original workbook's hash was unchanged.**

## Review Center

- **Internal findings** now include the scheduling findings of every model, taken from that model's current version only:
  - the latest run solved from exactly that problem: hard-rule violations from the independent validator, coverage shortfalls, infeasibility conflicts and the risk register;
  - the latest impact analysis of that version.
- **Review packages.** The export form lists the scheduling models (`schedule_model_ids`).
  - Every mode includes the scheduling findings.
  - Every mode except *findings only* also includes a `scheduling` section: the model's shifts, demand, rules and fairness policy, its employees by **id only** (team, FTE, qualifications, absence-day counts), the run status and optimisation quality exactly as measured, the impact summary, and the scenario change kinds a reviewer can use.
  - The WRP 1.0 package schema has a new optional `scheduling` property.
- **Finding classes:**
  - violations, shortfalls and conflicts → `confirmed`;
  - run risks: `existing_defect` → `confirmed`, `potential_risk` → `potential_problem`;
  - impact risks → `potential_problem`.
- **Employee names are withheld.** Employees appear by id only, and every string of a package that includes scheduling models has those models' employee names replaced by ids (also file metadata such as column names, and data extracts; labels of grid lines excluded from the import are replaced too). Engine texts (validator messages, conflicts, risk evidence, the model name, impact summaries) are scrubbed: every whole match of an employee's full name is replaced by that employee's id. A partial name (a first name alone) written into a free text by the user is not detected. Formula text and cell values from the workbook are never put in a package: workbook dependents are exported as kind, sheet, cell count and level, and risk evidence names a cell address. Sheet names are exported. Finding locations name the model and the run or impact id, not a source file, so the evidence check on response import raises no false "unknown source" warnings.
- **Reviewer proposals.** A reviewer proposes a scenario with the verification method `schedule_scenario`; WorkForge solves and validates it, and the user can add it to the model as a scenario from the Review Center. See [CLAUDE_EXCHANGE_E2E.md](CLAUDE_EXCHANGE_E2E.md).

## File Intelligence and X-Ray

- **On the file's page.** An inspected workbook lists the scheduling models imported from it, with sheet and range. It says whether the latest inspection's hash still matches the hash recorded at import (`unchanged`, `changed` or `not_inspected`).
- **The jobs re-check the file itself.** Write-back and the workbook part of an impact analysis re-hash the file, so they refuse a changed file even when it was not inspected again.
- **Routes and links.**
  - Route: `GET /projects/{p}/files/{f}/scheduling-links`.
  - The impact view links to Workbook X-Ray for the source workbook.

## Data Intelligence and the Rule Engine

The new-workbook export now has an **Assignments** sheet: one row per assignment.

| Column | Contents |
|---|---|
| Employee id | |
| Employee | |
| Team | |
| Date | |
| Weekday | |
| Shift | |
| Start | |
| End | |
| Hours | |
| Weighted hours | |
| Weekend | |

WorkForge never attaches files by itself. Grants come only from the user's file picker. Once the user saves the export and attaches it, File Intelligence detects the sheet as a table, and Data Intelligence and rules can use it. A test exports a schedule, attaches the saved file, inspects it, runs the Data Intelligence quality analysis on the Assignments table (the row count equals the number of assignments), and runs a rule "Hours ≤ 8": every 8.5-hour shift is reported as a violation.

The export's read-back checks the Assignments header, the row count, and each row's employee id, date and shift.

## Limitations

- **Rotation and fairness targets are derived from demand,** not from a solved schedule.
- **The formula analysis is static.** Names, INDIRECT/OFFSET, macros and cross-workbook links are not followed, and Excel's insert behaviour is not simulated.
- **File-link status uses the latest inspection.** Inspect the file again to refresh it.
- **Review packages identify people by model id.** A reviewer cannot tell who a person is, by design. Name scrubbing matches whole names only.
