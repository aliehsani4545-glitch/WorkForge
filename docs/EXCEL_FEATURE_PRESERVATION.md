# Excel feature preservation (.xlsx / .xlsm)

WorkForge **never saves over an original workbook**. Analyses (File Intelligence, X-Ray, structure) only read files: macros are never loaded or executed, and formulas are never recalculated.

Before WorkForge writes any modified copy, it must know what a save would lose. A standard library save does not preserve everything. `app/engines/workbook_structure/preservation.py` measures this for each workbook instead of assuming it:

1. Count features directly from the zip package (`package.read_package`). The count does not depend on any library's object model.
2. Load the workbook with openpyxl. For .xlsm, `keep_vba=True` carries the VBA project as an opaque binary part. Save it to a file in a private temporary directory.
3. Count the features of the saved copy the same way, including drawing objects by kind (chart frames, pictures, shapes, groups, connectors, VML shapes). Compare part kinds, ignoring renumbering such as `chart13.xml` → `chart3.xml`. Only empty drawing shells, the calculation chain, document properties and the shared-strings part are excluded from the part comparison.
4. Reopen both files and compare **every formula text and every literal value**, cell by cell.
5. Delete the temporary file. The original's SHA-256 hash is unchanged (asserted in the tests).

The result (`FeaturePreservation`) is stored with every structure analysis. It appears in Workbook X-Ray → Workbook structure → Compatibility.

## Matrix: openpyxl 3.1 save

The table below comes from the synthetic test fixtures and from a read-only analysis of a temporary copy of a real 24-sheet .xlsm scheduling workbook. The real workbook is never stored in the repository.

| Feature | Kept by an openpyxl save? | Evidence |
|---|---|---|
| Sheets, hidden and very hidden states | yes | real workbook 24 → 24, hidden 15 → 15; tests |
| Formulas (text) | yes | real workbook: 0 of 136,957 changed |
| Literal values | yes, except empty-text cells | real workbook: 0 of 38,068 changed; 8 cells holding `""` were not written back |
| Cached formula results | **no** | openpyxl writes formulas without cached values; Excel recalculates on open, other readers see unknown values |
| VBA project (`keep_vba=True`) | yes, byte-identical size | real workbook 203,776 → 203,776 bytes; test |
| VBA project (`keep_vba=False`) | **no** | test `test_saving_xlsm_without_keep_vba_is_reported_as_vba_loss` |
| Built-in names (print areas, print titles, filter ranges) | yes | real workbook 12 → 12 |
| Merged ranges, data validations, conditional formats | yes (counts) | real workbook 962 / 37 / 81 kept; tests |
| Sheet and workbook protection | yes (flags) | real workbook 12 / yes kept |
| Charts | count kept; **formatting not verified** | real workbook 10 → 10. openpyxl re-serialises charts from its own model, so styling it does not model can change |
| Drawings with content | count kept | real workbook 2 → 2, with 10 chart frames kept (10 → 10) and no shapes present. Two empty drawing shells (root element only) were dropped, which loses no content |
| Shapes, text boxes, buttons (DrawingML `sp`/`grpSp`/`cxnSp`) | **no** | test `test_shapes_next_to_a_chart_are_reported_lost`: a macro button beside a chart is dropped while the drawing count stays the same, so objects are counted by kind |
| Legacy VML shapes (comment boxes, form controls) | counted before/after | the check reports any loss; not measured on a real file |
| Slicers, timelines | **no** | test `test_unsupported_parts_are_reported_lost_not_silently_discarded` |
| Pivot tables, external links, OLE / ActiveX, form controls, threaded comments | not measured on a real file | counted from the package when present; the check reports any loss |
| Calculation chain | dropped | harmless, because Excel rebuilds it; not counted as a loss |
| Cell styles, column widths, print layout, chart/shape formatting | **not compared** | the check reports counts and cell contents only |

## How the result is used

- If any counted feature is lost or changed, a part kind is reduced, or any formula, value or empty-text cell changes, the result says `safe_to_save_with_library: false`. The summary then names what would be lost.
- `safe_to_save_with_library: true` means that every *counted* feature, every formula and every literal value survived. It is **not** a fidelity guarantee. The summary always says that styles, layout and chart formatting are not compared, and that cached results are dropped.
- The schedule export ([SCHEDULE_EXPORT.md](SCHEDULE_EXPORT.md)) writes a **new file**. It runs this check before writing and blocks the write until any listed loss is accepted. It then compares the *actual written copy* with the original (`compare_workbooks`, excluding the cells it changed on purpose) and reads back every changed cell.

## Measured cost

On the real 24-sheet workbook (136,957 formulas), the check took about 24 s on the development laptop. That covers one load and save, plus two full cell-level reloads. See [WORKBOOK_STRUCTURE.md](WORKBOOK_STRUCTURE.md) for the timing method.
