# Product experience audit (Part 13), 2026-12-03

Method: the production build, launched through Playwright with a temporary data folder and one empty project
("Audit"), walking all 16 sections in order. A screenshot and the main text of each were reviewed for:
empty/loading/error states, wording, "Planned" leftovers, and layout at 1900x930. Per-workflow behaviour is
covered by the e2e specs (one or more per section; see TESTING.md).

| Section | Empty state | Findings |
|---|---|---|
| Dashboard | "No projects yet" with a link to Projects | Shows backend health and, new, solver status (OR-Tools version and backends, or the reason it is unavailable). The engine card for File Intelligence did not mention documents: **fixed** |
| Projects | List, details, Risks, Cases, Activity, Backups; restore section | OK |
| File Explorer | "No files attached" with the add action | Supported-formats note omitted TXT/MD/XML/DOCX/PDF: **fixed**. Legacy .xls is still planned and says so |
| Data Studio | Points to File Explorer | OK |
| Workbook X-Ray | Explains that .xlsx/.xlsm are needed; compare needs two | OK |
| Rule Builder | Explains rules are bound to tables; templates | OK |
| Statistics Lab | Points to File Explorer | OK |
| Simulation Lab | Examples and "no results yet" | OK |
| Optimization Lab | Six examples with known optima stated | OK; with OR-Tools unavailable a solve shows "Solve failed" with the reason |
| Graph Studio | Explains the three sources; scheduling works without files | OK |
| Scheduling Lab | New, example, import | OK; same solver-unavailable handling |
| Comparison Studio | Explains what each comparison needs | OK |
| Report Studio | "No reports yet" | OK |
| Model Studio | Templates listed | Header title was cut to "Model S…" by the long summary: **fixed** (titles never shrink; summaries truncate with a tooltip) |
| Review Center | States that no AI service is contacted and imports are untrusted | OK |
| Settings | Defaults, diagnostics | OK |

No section shows "Planned". Not covered by this pass: keyboard-only navigation, screen-reader checks beyond
the accessible names the tests use, narrow window widths, and dark-theme contrast measurements.
