# Source parity and tool ports

Branches, each stacked on the one before: `robmintzes/source-parity` (foundation, PR #11),
`robmintzes/workspace-kit-array` (shared kit and Array Along Path, PR #12),
`robmintzes/gpl-tools` (a license per tool, and Reload, PR #14),
`robmintzes/pattern-studio` (Pattern Studio, and the kit it needs, PR #15),
`robmintzes/copy-filters` (Copy Filters, PR #16), `robmintzes/inplace-to-loadable` (InPlace to Loadable, PR #17),
`robmintzes/renumber-along-path` (Renumber Along Path, PR #18),
`robmintzes/spline-to-arcs` (Spline to Arcs, PR #19), `robmintzes/segment-slicer` (Segment Slicer, PR #20),
`robmintzes/grid-bubbles` (Grid Bubbles, PR #21), `robmintzes/crop-adjust` (Bulk Crop Adjust, PR #22),
`robmintzes/copy-scope-boxes` (Copy Scope Boxes, PR #23), `robmintzes/material-legend` (Material Legend, PR #24),
`robmintzes/type-mark-sync` (Type Mark Sync, PR #25).

## Goal

Rob, 2026-12-27: port more of the design-technology test toolbar to the BIMxBert design,
keep already ported tools in step with their source, and involve GPT and Gemini models.
The tools are eventually for other firms, so ports keep full Revit behavior.

## Scope decisions

- Parity is one way: design-technology to Formwork. Nothing is written there.
- **Under GPL-3.0-only, one folder each** (Rob, 2026-12-27, [ADR 0011](../decisions/0011-tools-under-gpl.md)):
  Pattern Studio and Reload (pyRevit); Renumber Along Path, Legend Labels, InPlace to Loadable
  (pyChilizer); Copy Filters, 3D by Workset (EF-Tools). The rest of Formwork stays MIT.
- **Waiting on Rob:** the six tools that credit Junho Lee. Compared line by line on 2026-12-27, none of Junho's code is in
  today's versions. Legend Labels' first version was pyChilizer's with nothing added, and 3D by Workset's had about 30 lines of
  Junho's (the coordination view type, and its template's worksets). Those two, Tag Doctor, Replace Element, 3D by Scope
  Box and BIM Help have since been rewritten, and share only stock lines such as imports with what Junho wrote. Rob was
  asked whether to port them on that basis, with the credit kept. Not started until Rob says so.
- **Left out for now:** the Mask View buttons (Shuang Bi), with no permission recorded. Not compared.
- **Pattern Studio is in,** with pyRevit's engine as it is. A clean-room replacement was started
  and stopped the same day; it stays on `robmintzes/pattern-engine`, unmerged.

## State

- `tools/source_parity.py` compares every ported file with its pin; the map is
  `docs/product/source-parity.json`.
- The window host runs beside pyRevit 7's own WebView2 (FOUNDATION_SPEC 8.5, R09). The old
  host failed in three of eight preload orders on pyRevit's engine; the new one passes all.
- `tests/test_web_host_ironpython.py` runs generated code on pyRevit's IronPython, on both
  .NET runtimes, with a real off-screen browser. It says nothing about the Revit API.

## Open

1. **Live runs, ready to do.** `D:/Live Check/BIMxBert` holds the PR #24 version, and Rob's pyRevit
   loads that folder (settings backed up beside the original as
   `pyRevit_config.ini.bak-2026-12-27-before-bimxbert-live-check`). In Revit 2024 to 2027: Web Tool
   Demo first, then Array Along Path, Copy Filters, InPlace to Loadable, Renumber Along Path,
   Spline to Arcs, Segment Slicer, Grid Bubbles, Bulk Crop Adjust, Copy Scope Boxes, Material Legend, Pattern Studio and Reload. Type Mark Sync (PR #25) is
   not in it yet: its last fixes haven't been reviewed. Each tool's list is at the end of its guide (`docs/toolbar/tools/` there). Nothing generated here has run in Revit yet.
2. Bugs the source tools share are reported there: Array Along Path in issue #874, Copy Filters in #875. InPlace to
   Loadable's and Renumber Along Path's (RELEASE_RECORD R14 and R15, "Changed") are not reported yet; ask Rob. The one to fix
   there first: Renumber Along Path refuses every arc, and doors take whatever is written to their room as its number.
   Spline to Arcs' (R16) are not reported either: the window doesn't open in a project with a wall type whose layers change
   with its height, a sharp bend can pass unseen, and settings aren't kept when a wall type's name isn't ASCII.
   Segment Slicer's (R17) neither: in Revit 2027 it slices nothing, because Autodesk removed the call it finds crossings
   with, and close to a corner it can delete the wrong side. Grid Bubbles' (R18) neither: a head whose grid Revit won't read can go
   to 2D without a word, and grids drawn at exactly 15 degrees belong to an edge or not by chance. Bulk Crop Adjust's (R19) neither: it doesn't look at how
   its transaction ended, and reports a crop as done when its view has turned with its scope box. Copy Scope Boxes' (R20) neither: one scope box that Revit
   refuses undoes all. Material Legend's (R21) neither: it says that a legend is up to date and changes its types all the same, writes
   over labels that were edited in Revit, and goes by element ids that can change when a workshared project is synchronized.
   Type Mark Sync's (R22) neither: it takes an underlayment's mark for a finish that has none, and a dimension or a UL number in a
   type's name for a code.
3. The licensed tools: Reload, Pattern Studio, Copy Filters, InPlace to Loadable and Renumber Along Path are built. Left are
   Legend Labels and 3D by Workset, once they are cleared.
4. Then the other review-table tools: Materials Batch and Auto Tag. Tag Legend is Legend Labels under its old name,
   so it waits with the tools that credit Junho Lee.

5. Copy Filters shares no code with EF-Tools' original, only its credit and history. It is under GPL-3.0-only as
   decided; whether to make it MIT is Rob's to say. Its template inventory, planner and runner would suit other
   view-template tools, which is when the question starts to matter. Rob asked for the pros and cons of moving all of
   Formwork to GPL-3.0; the advice given was to keep the split (it would reach the tools firms build on the kit, and
   is hard to undo).

## Incremental Edit Log

- 2026-12-27: Tracker and IronPython rig built by GPT-6.2 Sol, reviewed and merged by
  Claude Opus 5.6, which wrote the host and kit changes.
- 2026-12-27: Array Along Path and the shared kit written by Opus; reviewed by GPT-6.3 Astra,
  Gemini 4 Neon and Claude Fable 5.2. Pattern engine written clean-room by Sol.
- 2026-12-27: Pattern Studio. Python modules ported by GPT-6.2 Sol; kit menus and the page's logic by two Claude
  Sonnet 5.6 builders; the Revit side, the look and the joining by Opus. Code reviewed by GPT-6.3 Astra, Gemini 4
  Neon and Claude Fable 5.2 (in Astra's place for round two, at its usage limit); interface by Fable, fixes by Sonnet
  and Opus. Both reviews had their two rounds.
- 2026-12-27: Copy Filters. The Python side, the stand-in Revit and the joining by Opus; the page and the planner tests by
  Claude Sonnet 5.6. Code reviewed by GPT-6.3 Astra (both rounds) and Gemini 4 Neon; interface by Claude Fable 5.2 (both
  rounds), fixes by Sonnet and Opus.
- 2026-12-28: InPlace to Loadable. The Python side, the stand-in Revit and the fixes by Opus; the page by Claude Sonnet 5.6.
  Code reviewed by GPT-6.3 Astra (both rounds) and Gemini 4 Neon; interface by Claude Fable 5.2 (both rounds).
- 2026-12-28: Renumber Along Path. The rules without Revit ported by Claude Sonnet 5.6, side by side with the source on 72,000
  cases, and the page by a second Sonnet; the Revit side, the stand-in Revit, the joining and the fixes by Opus. Code reviewed
  by GPT-6.3 Astra (both rounds) and Gemini 4 Neon; interface by Claude Fable 5.2 (both rounds).
- 2026-12-28: Spline to Arcs. The modules without Revit ported by Claude Sonnet 5.6, side by side with the source on 20,000 cases
  for each function; the drawing and the page by two more Sonnets; the Revit side, the stand-in Revit, the joining and the
  fixes in Python by Opus. Code reviewed by GPT-6.3 Astra (both rounds) and Gemini 4 Neon; interface by Claude Fable 5.2.
- 2026-12-28: Segment Slicer. The geometry without Revit ported by Claude Sonnet 5.6, side by side with the source, and the page
  by a second Sonnet; the Revit side, the stand-in Revit and the fixes in Python by Opus. Code reviewed by GPT-6.3 Astra (both
  rounds) and Gemini 4 Neon; interface by Claude Fable 5.2.
- 2026-12-28: Grid Bubbles. The rules without Revit ported by Claude Sonnet 5.6, side by side with the source on 20,000 cases for
  each function, and the page by a second Sonnet; the Revit side, the stand-in Revit and the last fixes by Opus. Code reviewed by
  GPT-6.3 Astra and Gemini 4 Neon, and again by Neon in Astra's place (Codex limit); interface by Claude Fable 5.2 (both rounds).
- 2026-12-28: Bulk Crop Adjust. Everything in Python and the stand-in Revit by Opus, side by side with the source's decisions on 60,000
  cases; the page by Claude Sonnet 5.6. Code reviewed by Gemini 4 Neon (both rounds) and Claude Fable 5.2, in GPT-6.3 Astra's place
  (Codex limit); interface by Fable (both rounds).
- 2026-12-28: Copy Scope Boxes. Everything in Python and the stand-in Revit by Opus; the page by Claude Sonnet 5.6. Code reviewed by
  Gemini 4 Neon (both rounds) and Claude Fable 5.2, in GPT-6.3 Astra's place (Codex limit); interface by Fable (both rounds).
- 2026-12-28: Material Legend. The rules and the plan without Revit ported by Claude Sonnet 5.6, side by side with the source on 20,000
  cases for each function, and the page by a second Sonnet; the Revit side, the stand-in Revit and the fixes by Opus. Code reviewed by
  Gemini 4 Neon (both rounds) and Claude Fable 5.2, in GPT-6.3 Astra's place (Codex limit); interface by Fable (both rounds).
- 2026-12-28: Type Mark Sync. The rules and the Excel file ported by Claude Sonnet 5.6, side by side with the source on 60,000
  records, and the page by a second Sonnet; the plan, the Revit side, the stand-in Revit and the fixes by Opus. Code reviewed by
  Gemini 4 Neon and GPT-6.3 Astra (both rounds, the second one with "no" to a live project before its findings were fixed);
  interface by Claude Fable 5.2 (both rounds).
