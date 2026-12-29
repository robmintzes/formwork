# Source parity and tool ports

Branches, each stacked on the one before: `robmintzes/source-parity` (foundation, PR #11),
`robmintzes/workspace-kit-array` (shared kit and Array Along Path, PR #12),
`robmintzes/gpl-tools` (a license per tool, and Reload, PR #14),
`robmintzes/pattern-studio` (Pattern Studio, and the kit it needs, PR #15),
`robmintzes/copy-filters` (Copy Filters, PR #16).

## Goal

Rob, 2026-12-27: port more of the design-technology test toolbar to the BIMxBert design,
keep already ported tools in step with their source, and involve GPT and Gemini models.
The tools are eventually for other firms, so ports keep full Revit behavior.

## Scope decisions

- Parity is one way: design-technology to Formwork. Nothing is written there.
- **Under GPL-3.0-only, one folder each** (Rob, 2026-12-27, [ADR 0011](../decisions/0011-tools-under-gpl.md)):
  Pattern Studio and Reload (pyRevit); Renumber Along Path, Legend Labels, InPlace to Loadable
  (pyChilizer); Copy Filters, 3D by Workset (EF-Tools). The rest of Formwork stays MIT.
- **Left out for now:** tools credited to others with no permission recorded. Tag Doctor,
  Replace Element, 3D by Scope Box, BIM Help (Junho Lee); the Mask View buttons (Shuang Bi).
- **Waiting on Rob:** Legend Labels and 3D by Workset also credit Junho Lee, on top of the GPL authors. The
  decision for GPL-3.0 covers the GPL part only, so neither is started until Junho's part is cleared.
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

1. **Live runs, ready to do.** `D:/Live Check/BIMxBert` holds the PR #16 version, and Rob's pyRevit
   loads that folder (settings backed up beside the original as
   `pyRevit_config.ini.bak-2026-12-27-before-bimxbert-live-check`). In Revit 2024 to 2027: Web Tool
   Demo first, then Array Along Path, Copy Filters, Pattern Studio and Reload. Each tool's list is at the end of its
   guide (`docs/toolbar/tools/` there). Nothing generated here has run in Revit yet.
2. The Array Along Path bugs that the source tool shares are reported there as issue #874.
3. The licensed tools: Reload, Pattern Studio and Copy Filters are built and reviewed. Next are InPlace to Loadable and
   Renumber Along Path, then Legend Labels and 3D by Workset once they are cleared.
4. Then Spline to Arcs, Segment Slicer, Grid Bubbles, Crop Adjust, and the review-table tools.

5. Copy Filters shares no code with EF-Tools' original, only its credit and history. It is under GPL-3.0-only as
   decided; whether to make it MIT is Rob's to say. Its template inventory, planner and runner would suit other
   view-template tools, which is when the question starts to matter.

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
