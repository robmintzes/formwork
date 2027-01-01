# pyRevit Toolbar Specification

This document is the machine-parseable and human-readable specification of the toolbar ribbon layout. AI coding agents use this file to understand where tools should be created, what parameters they require, and what risk classification they hold.

---

# [TB-PLACEHOLDER-TOOLS] Placeholder Tools Tab

```yaml
tab:
  id: placeholder-tools
  display_name: Placeholder Tools
  purpose: template
  audience: general_users
  lifecycle_stage: sandbox
  repo_extension_path: extensions/Placeholder.extension
  source_path: extensions/Placeholder.extension/PlaceholderTab.tab
```

> The default sandbox tab for template tools.

## [TB-PLACEHOLDER-TOOLS-PANEL] Placeholder Panel

```yaml
tools:
  - id: hello-button
    display_name: Hello Button
    type: PushButton
    category: utility
    risk: Low
    lifecycle_stage: sandbox
    description: Displays a read-only greeting with the active project, active view, and non-template view count.
    source_path: extensions/Placeholder.extension/PlaceholderTab.tab/PlaceholderPanel.panel/HelloButton.pushbutton
```

## Generated tool registration: Array Along Path

The opt-in `array-along-path` surface registers `array-along-path` (Array Along
Path, PushButton, geometry, Medium risk, sandbox) in the generated firm's
**Elements** panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source
templates are `formwork_engine/templates/array_along_path/`; its generated
bundle is `extensions/<extension>.extension/<tab>.tab/Elements.panel/ArrayAlongPath.pushbutton`.
The adapter emits `docs/toolbar/spec.d/array-along-path.md` with the concrete
paths, so generated workspace validators check the actual ribbon mapping.
It creates copies along lines or walls in a single undoable transaction after a live HTML preview;
live Revit verification is required before production use.

## Generated tool registration: Spline to Arcs

The opt-in `spline-to-arcs` surface registers `spline-to-arcs` (Spline to Arcs, PushButton, geometry, High risk,
sandbox) in the generated firm's **Elements** panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source
templates are `formwork_engine/templates/spline_to_arcs/`; its generated bundle is
`extensions/<extension>.extension/<tab>.tab/Elements.panel/SplineToArcs.pushbutton`. After its window closes it replaces
one spline with arcs, and can build walls on them and dimension them, in a single undoable step. High risk, because it
deletes the spline; live Revit verification is required before production use.

## Generated tool registration: Segment Slicer

The opt-in `segment-slicer` surface registers `segment-slicer` (Segment Slicer, PushButton, geometry, High risk,
sandbox) in the generated firm's **Elements** panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source
templates are `formwork_engine/templates/segment_slicer/`; its generated bundle is
`extensions/<extension>.extension/<tab>.tab/Elements.panel/SegmentSlicer.pushbutton`. After its window closes it replaces
curves with the pieces that cutting curves split them into, and can leave out those inside or outside a closed boundary,
in a single undoable step. High risk, because it deletes the curves; live Revit verification is required before production
use.

## Generated tool registration: InPlace to Loadable

The opt-in `inplace-to-loadable` surface registers `inplace-to-loadable` (InPlace to Loadable, PushButton,
families, High risk, sandbox) in the generated firm's **Elements** panel. It requires `web-host`, `ui-kit` and
`pyrevit-sample`. Its source templates are `formwork_engine/templates/inplace_to_loadable/`; its generated
bundle is `extensions/<extension>.extension/<tab>.tab/Elements.panel/InPlaceToLoadable.pushbutton`. After its
window closes it builds a family, places it where the in-place original is, and deletes the original only when
the user chose that, in a single undoable transaction. It is adapted from pyChilizer and is under GPL-3.0-only
([ADR 0011](../decisions/0011-tools-under-gpl.md)); live Revit verification is required before production use.

## Generated tool registration: Copy Filters

The opt-in `copy-filters` surface registers `copy-filters` (Copy Filters, PushButton, graphics, High
risk, sandbox) in the generated firm's **Graphics** panel. It requires `web-host`, `ui-kit` and
`pyrevit-sample`. Its source templates are `formwork_engine/templates/copy_filters/`; its generated bundle
is `extensions/<extension>.extension/<tab>.tab/Graphics.panel/CopyFilters.pushbutton`. It adds view filters
to view templates, or to a copy of one that takes some of its views, one transaction per template, after a
preview the user confirms with a button that says what will change. It follows an EF-Tools tool and is under
GPL-3.0-only ([ADR 0011](../decisions/0011-tools-under-gpl.md)); live Revit verification is required before
production use.

## Generated tool registration: Renumber Along Path

The opt-in `renumber-along-path` surface registers `renumber-along-path` (Renumber Along Path, PushButton,
numbering, Medium risk, sandbox) in the generated firm's **Annotation** panel. It requires `web-host`, `ui-kit` and
`pyrevit-sample`. Its source templates are `formwork_engine/templates/renumber_along_path/`; its generated bundle
is `extensions/<extension>.extension/<tab>.tab/Annotation.panel/RenumberAlongPath.pushbutton`. After its window
closes it writes numbers in the order of a drawn path, and can arrange a sheet's viewports, in a single undoable
transaction. It is adapted from pyChilizer and is under GPL-3.0-only
([ADR 0011](../decisions/0011-tools-under-gpl.md)); live Revit verification is required before production use.

## Generated tool registration: Grid Bubbles

The opt-in `grid-bubbles` surface registers `grid-bubbles` (Grid Bubbles, PushButton, annotation, Medium risk, sandbox) in
the generated firm's **Annotation** panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source templates are
`formwork_engine/templates/grid_bubbles/`; its generated bundle is
`extensions/<extension>.extension/<tab>.tab/Annotation.panel/GridBubbles.pushbutton`. It shows and hides grid bubbles in
the views the user picks, and moves the 2D ends of grids to a common line in each of them, in a single undoable step.
Medium risk, because it changes many views at once; live Revit verification is required before production use.

## Generated tool registration: Bulk Crop Adjust

The opt-in `crop-adjust` surface registers `crop-adjust` (Bulk Crop Adjust, PushButton, views, Medium risk, sandbox) in the
generated firm's **Views** panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source templates are
`formwork_engine/templates/crop_adjust/`; its generated bundle is
`extensions/<extension>.extension/<tab>.tab/Views.panel/CropAdjust.pushbutton`. It expands, shrinks or resizes the crops of
the views the user picks, and their annotation crops, in a single undoable step. Medium risk, because it changes many views at
once; live Revit verification is required before production use.

## Generated tool registration: Copy Scope Boxes

The opt-in `copy-scope-boxes` surface registers `copy-scope-boxes` (Copy Scope Boxes, PushButton, views, Low risk, sandbox) in
the generated firm's **Views** panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source templates are
`formwork_engine/templates/copy_scope_boxes/`; its generated bundle is
`extensions/<extension>.extension/<tab>.tab/Views.panel/CopyScopeBoxes.pushbutton`. It copies scope boxes from loaded links into
the project, in a single undoable step. Low risk, because it only adds elements; live Revit verification is required before
production use.

## Generated tool registration: 3D by Workset and 3D by Scope Box

The opt-in `3d-by-workset` and `3d-by-scope-box` surfaces register `3d-by-workset` (3D by Workset) and `3d-by-scope-box` (3D by Scope Box),
both PushButton, views, Low risk, sandbox, in the generated firm's **Views** panel. They require `web-host`, `ui-kit` and
`pyrevit-sample`. They are one tool and share its source templates, `formwork_engine/templates/views_3d/`; the generated bundles are
`extensions/<extension>.extension/<tab>.tab/Views.panel/ThreeDByWorkset.pushbutton` and `ThreeDByScopeBox.pushbutton` beside it. They
make a 3D view for each checked workset or scope box, with one undoable step for each view, and change nothing that is there. They follow
EF-Tools and are under GPL-3.0-only ([ADR 0011](../decisions/0011-tools-under-gpl.md)); live Revit verification is required before
production use.

## Generated tool registration: Material Legend

The opt-in `material-legend` surface registers `material-legend` (Material Legend, PushButton, materials, Medium risk, sandbox)
in the generated firm's **Materials** panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source templates are
`formwork_engine/templates/material_legend/`; its generated bundle is
`extensions/<extension>.extension/<tab>.tab/Materials.panel/MaterialLegend.pushbutton`. It draws a legend of materials in a
drafting or legend view, with a filled-region type for each material, and updates it in place, in a single undoable step. It
changes and deletes only what it made. Medium risk, because its types are shared by every legend that shows the same material;
live Revit verification is required before production use.

## Generated tool registration: Type Mark Sync

The opt-in `type-mark-sync` surface registers `type-mark-sync` (Type Mark Sync, PushButton, materials, Medium risk, sandbox)
in the generated firm's **Materials** panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source templates are
`formwork_engine/templates/type_mark_sync/`; its generated bundle is
`extensions/<extension>.extension/<tab>.tab/Materials.panel/TypeMarkSync.pushbutton`. It writes the Material Mark of the finish
layer into the Type Mark of floor, ceiling, roof and Generic Model types, and can change the code in their names. It writes to
types only: never to a material, a family's name or an element in the model. Medium risk, because a type is shared by everything
that is made of it; live Revit verification is required before production use.

## Generated tool registration: Materials Batch

The opt-in `materials-batch` surface registers `materials-batch` (Materials Batch, PushButton, materials, High risk, sandbox)
in the generated firm's **Materials** panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source templates are
`formwork_engine/templates/materials_batch/`; its generated bundle is
`extensions/<extension>.extension/<tab>.tab/Materials.panel/MaterialsBatch.pushbutton`. It keeps the materials of a project in
step with a material library, an Excel file with a row for each material: it creates, renames and changes materials, renames
or deletes those that the library no longer has, and writes the graphics that it applied back into the file. High risk, because
it deletes materials and writes to a user's workbook; live Revit verification is required before production use.

## Generated tool registration: Auto Tag

The opt-in `auto-tag` surface registers `auto-tag` (Auto Tag, PushButton, annotation, Medium risk, sandbox) in the generated
firm's **Annotation** panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source templates are
`formwork_engine/templates/auto_tag/`; its generated bundle is
`extensions/<extension>.extension/<tab>.tab/Annotation.panel/AutoTag.pushbutton`. It puts tags on what has none, in one floor,
ceiling or area plan or in many, with a tag type and a place for each category. It only makes tags, and it can take back those
of its last run. Medium risk, because one press can make thousands of them; live Revit verification is required before
production use.

## Generated tool registration: Tag Doctor

The opt-in `tag-doctor` surface registers `tag-doctor` (Tag Doctor, PushButton, annotation, High risk, sandbox) in the generated
firm's **Annotation** panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source templates are
`formwork_engine/templates/tag_doctor/`; its generated bundle is
`extensions/<extension>.extension/<tab>.tab/Annotation.panel/TagDoctor.pushbutton`. It finds tags that will print wrong, and opens
sheets to read what material tags print. On request it moves tags out and back to refresh them, puts a tag that lost its element on
another, or deletes such tags, each in a single undoable step. High risk, because it deletes tags; live Revit verification is
required before production use.

## Generated tool registration: Legend Labels

The opt-in `legend-labels` surface registers `legend-labels` (Legend Labels, PushButton, annotation, Medium risk, sandbox) in the
generated firm's **Annotation** panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source templates are
`formwork_engine/templates/legend_labels/`; its generated bundle is
`extensions/<extension>.extension/<tab>.tab/Annotation.panel/LegendLabels.pushbutton`. It writes the values of a type next to each
legend component as text notes, or brings them up to date, in a single undoable step. It changes and deletes only its own notes. It
is adapted from pyChilizer and is under GPL-3.0-only ([ADR 0011](../decisions/0011-tools-under-gpl.md)); live Revit verification is
required before production use.

## Generated tool registration: Replace Element

The opt-in `replace-element` surface registers `replace-element` (Replace Element, PushButton, elements, High risk, sandbox) in the
generated firm's **Elements** panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source templates are
`formwork_engine/templates/replace_element/`; its generated bundle is
`extensions/<extension>.extension/<tab>.tab/Elements.panel/ReplaceElement.pushbutton`. It puts another family type in the place of
the picked elements, also one of another category, after a preview, in a single undoable step. High risk, because across categories
it deletes the old elements, with their dimensions; live Revit verification is required before production use.

## Generated tool registration: BIM Help

The opt-in `bim-help` surface registers `bim-help` (BIM Help, PushButton, support, Low risk, sandbox) in the generated firm's
**Support** panel. It requires `ui-kit` and `pyrevit-sample`. Its source templates are `formwork_engine/templates/bim_help/`; its
generated bundle is `extensions/<extension>.extension/<tab>.tab/Support.panel/BIMHelp.pushbutton`. It starts a mail to the firm's
help address, opens its support page, or opens its form for suggestions, as far as `identity.links` has them. It never touches the
model.

## Generated tool registration: Pattern Studio

The opt-in `pattern-studio` surface registers `pattern-studio` (Pattern Studio, PushButton,
materials, Medium risk, sandbox) in the generated firm's **Materials** panel. It requires
`web-host`, `ui-kit` and `pyrevit-sample`. Its source templates are
`formwork_engine/templates/pattern_studio/`; its generated bundle is
`extensions/<extension>.extension/<tab>.tab/Materials.panel/PatternStudio.pushbutton`. It creates or
updates a fill pattern, its filled region type and a guide view in one undoable transaction group, after
its window closes. Its engine is pyRevit's, and the tool is under GPL-3.0-only
([ADR 0011](../decisions/0011-tools-under-gpl.md)); live Revit verification is required before production use.

## Generated tool registration: Reload

The opt-in `reload-pyrevit` surface registers `reload-pyrevit` (Reload, PushButton,
utility, Low risk, sandbox) in the generated firm's **Support** panel. It requires
`pyrevit-sample`. Its source templates are `formwork_engine/templates/reload_pyrevit/`; its
generated bundle is `extensions/<extension>.extension/<tab>.tab/Support.panel/Reload.pushbutton`.
It opens no transaction. It is adapted from pyRevit and is under GPL-3.0-only
([ADR 0011](../decisions/0011-tools-under-gpl.md)).

## Generated tool registration: Sheet Export

The opt-in `sheet-export` surface registers `sheet-export` (Sheet Export, PushButton, output, Medium risk, sandbox) in the generated
firm's **Output** panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source templates are
`formwork_engine/templates/sheet_export/`; its generated bundle is
`extensions/<extension>.extension/<tab>.tab/Output.panel/SheetExport.pushbutton`. It exports sheets to PDF, DWG or both and combines
the PDFs. It changes nothing in the project. Medium risk, because it replaces files of the same name in the folder that the user
chooses. The old ones move to `_Export Reports` and are never deleted; live Revit verification is required before production use.

## Generated tool registration: Align Scope Box and Align Section Box

The opt-in `align-scope-box` and `align-section-box` surfaces register `align-scope-box` (Medium risk) and `align-section-box` (Low risk;
both PushButtons, views, sandbox) in the generated firm's **Views** panel. They require `web-host`, `ui-kit` and `pyrevit-sample`. Their source templates
are `formwork_engine/templates/align_boxes/`; the generated bundles are `AlignScopeBox.pushbutton` and `AlignSectionBox.pushbutton` in
`extensions/<extension>.extension/<tab>.tab/Views.panel`. They turn a box in plan until it is in line with what the user clicks, in a
single undoable step; live Revit verification is required before production use.

## Generated tool registration: 3D by Selection

The opt-in `3d-by-selection` surface registers `3d-by-selection` (PushButton, views, Low risk, sandbox) in the generated firm's **Views**
panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source templates are `formwork_engine/templates/selection_3d/`; the
generated bundle is `ThreeDBySelection.pushbutton` in `extensions/<extension>.extension/<tab>.tab/Views.panel`. It makes one 3D view with
a section box in a single undoable step; live Revit verification is required before production use.

## Generated tool registration: Curve Boolean

The opt-in `curve-boolean` surface registers `curve-boolean` (PushButton, elements, Medium risk, sandbox) in the generated firm's
**Elements** panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source templates are
`formwork_engine/templates/curve_boolean/`; the generated bundle is `CurveBoolean.pushbutton` in
`extensions/<extension>.extension/<tab>.tab/Elements.panel`. It makes lines or regions in a single undoable step, and deletes the selected
curves only when asked to; live Revit verification is required before production use.

## Generated tool registration: Custom Spot Elevation

The opt-in `custom-spot-elevation` surface registers `custom-spot-elevation` (PushButton, annotation, Medium risk, sandbox) in the
generated firm's **Annotation** panel. It requires `web-host`, `ui-kit` and `pyrevit-sample`. Its source templates are
`formwork_engine/templates/spot_elevation/`; the generated bundle is `CustomSpotElevation.pushbutton` in
`extensions/<extension>.extension/<tab>.tab/Annotation.panel`. It makes one spot elevation, and adds a label to the family of its symbol
when the user chose one that isn't there; live Revit verification is required before production use.

## Generated tool registration: Level Pair, Add Finish Levels and Add Slab Levels

The opt-in `level-pair`, `add-finish-levels` and `add-slab-levels` surfaces register `level-pair` (Level Pair), `add-finish-levels` (Add Finish Levels) and `add-slab-levels` (Add Slab Levels; all three PushButtons, levels, Medium risk, sandbox)
in the generated firm's **Levels** panel. They require `web-host`, `ui-kit` and `pyrevit-sample`. Their source templates are `formwork_engine/templates/level_tools/`; the generated bundles are `LevelPair.pushbutton`,
`AddFinishLevels.pushbutton` and `AddSlabLevels.pushbutton` in `extensions/<extension>.extension/<tab>.tab/Levels.panel`. They make and rename levels in a single undoable step, and never move one that is there. Names come from
`revit_standards` in `firm.json`, or from the project; live Revit verification is required before production use.

## Generated tool registration: Show Own Grids & Levels Only

The opt-in `own-grids-levels` surface registers `own-grids-levels` (Show *short name* Grids & Levels Only, PushButton, levels, Medium risk, sandbox) in the generated firm's **Levels** panel. It requires `web-host`, `ui-kit` and
`pyrevit-sample`. Its source templates are `formwork_engine/templates/own_grids/`; its generated bundle is `extensions/<extension>.extension/<tab>.tab/Levels.panel/OwnGridsLevels.pushbutton`. It makes or changes one view filter and has the
chosen view templates hide with it. When asked to, it makes a workset and moves the project's grids and levels there. All of it is one undoable step; live Revit verification is required before production use.
