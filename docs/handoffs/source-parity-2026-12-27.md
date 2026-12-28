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
`robmintzes/type-mark-sync` (Type Mark Sync, PR #25), `robmintzes/materials-batch` (Materials Batch, PR #26), `robmintzes/auto-tag` (Auto Tag, PR #27).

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

1. **Live runs, ready to do, on throwaway models.** `D:/Live Check/BIMxBert` holds the PR #27 version, and Rob's pyRevit
   loads that folder (settings backed up beside the original as
   `pyRevit_config.ini.bak-2026-12-27-before-bimxbert-live-check`). In Revit 2024 to 2027: Web Tool
   Demo first, then Array Along Path, Copy Filters, InPlace to Loadable, Renumber Along Path,
   Spline to Arcs, Segment Slicer, Grid Bubbles, Bulk Crop Adjust, Copy Scope Boxes, Material Legend, Type Mark Sync, Materials
   Batch, Auto Tag, Pattern Studio and Reload. Each tool's list is at the end of its guide (`docs/toolbar/tools/` there). Nothing generated here has run
   in Revit yet. GPT's late reviews of the last four tools (2026-12-28) said yes to throwaway models and no to real projects; their
   findings are fixed, and no other model has seen those fixes.
2. **Undo in a workshared project** is to be measured there, too. Once, on a Revit 2022 cloud model, a commit that borrowed an
   element cleared the undo history. Every tool but Type Mark Sync says that one Undo takes everything back. Rob, 2026-12-28:
   change that line if it is known to be wrong. It isn't yet, so it stays.
3. Bugs that the source tools share are reported in design-technology: Array Along Path #874, Copy Filters #875, Segment Slicer
   #877, InPlace to Loadable #878, Renumber Along Path #879, Grid Bubbles #880, Bulk Crop Adjust #881, Copy Scope Boxes #882,
   Spline to Arcs #883, Material Legend #885, Type Mark Sync #886, Materials Batch #887,
   Auto Tag #888. Rob gives #877 to an agent there: Revit 2027 has
   no `Curve.Intersect` that the source calls, and in any year it can delete on the wrong side of a boundary.
4. The licensed tools: Reload, Pattern Studio, Copy Filters, InPlace to Loadable and Renumber Along Path are built. Left are
   Legend Labels and 3D by Workset, once they are cleared.
5. The other review-table tools (Rob, 2026-12-28: once the reviews and their fixes are done, which they are).
   **Materials Batch** is built and reviewed (#26, on top of #25). A third code review is worth it before it runs on
   a real project; a throwaway model and a copy of a library don't need one. **Auto Tag** is built and reviewed (#27, on top of #26), with
   the same advice: GPT said yes to a throwaway model and no to a real project, and nobody has seen the fixes of its last 13 findings. In
   Revit, look first at where tags with a leader land, at a rotated plan, at a view with an underlay, and at what Take back deletes: those
   rest on Autodesk's documentation alone. That was the last tool that isn't waiting for an answer. Tag Legend is Legend Labels under its old name, so it waits with the tools that credit
   Junho Lee.

6. Copy Filters shares no code with EF-Tools' original, only its credit and history. It is under GPL-3.0-only as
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
- 2026-12-28: GPT-6.3 Astra's late reviews, which Rob asked for: a third round of Type Mark Sync, and a first look at Bulk Crop
  Adjust, Copy Scope Boxes and Material Legend, which had been reviewed while Astra was at its limit. 40 findings. Bulk Crop Adjust
  and Copy Scope Boxes fixed by two Opus builders, the other two and the merging by Opus.
- 2026-12-28: Materials Batch, the Python side. The rules without Revit ported by Claude Sonnet 5.6, side by side with the source on 30,000
  libraries; the library file and the hidden Excel by a second Sonnet, tried with the real Excel; the Revit side, the run, the
  window's logic, the import and the stand-ins by Opus. The firm's standard is a file that each firm fills (`standards.csv`).
- 2026-12-28: Materials Batch, the rest. The page by a third Sonnet, the joining and the fixes by Opus. Code reviewed by GPT-6.3 Astra (both
  rounds) and Gemini 4 Neon; interface by Claude Fable 5.2 (both rounds).
- 2026-12-28: Auto Tag. The Python side, the stand-in Revit and the fixes by Opus, with the rules side by side with the source on 40,000 cases;
  the page by Claude Sonnet 5.6, and its fixes after the first review by a second Sonnet. Code reviewed by GPT-6.3 Astra (both rounds) and
  Gemini 4 Neon; interface by Claude Fable 5.2 (both rounds).
