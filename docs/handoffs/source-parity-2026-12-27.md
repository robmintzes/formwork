# Source parity and tool ports

Branches, each stacked on the one before: `robmintzes/source-parity` (foundation, PR #11),
`robmintzes/workspace-kit-array` (shared kit and Array Along Path), `robmintzes/pattern-engine`
(the first part of Pattern Studio).

## Goal

Rob, 2026-12-27: port more of the design-technology test toolbar to the BIMxBert design,
keep already ported tools in step with their source, and involve GPT and Gemini models.
The tools are eventually for other firms, so ports keep full Revit behavior.

## Scope decisions

- Parity is one way: design-technology to Formwork. Nothing is written there.
- **Left out for now** because Formwork is public and MIT. GPL-3.0 origin: Renumber Along
  Path, Legend Labels, InPlace to Loadable (pyChilizer); Copy Filters, 3D by Workset
  (EF-Tools); Reload (pyRevit). Credited to others, no permission recorded: Tag Doctor,
  Replace Element, 3D by Scope Box, BIM Help (Junho Lee); the Mask View buttons (Shuang Bi).
- **Pattern Studio is in** (Rob, 2026-12-27). Its `patmaker.py` shares more than half its
  lines with pyRevit's, so the pattern engine is rewritten clean-room: a behavior spec from
  the public `.pat` format and the tool's own inputs and outputs, then an implementation by
  someone who has not read either copy. The end of its `ui/js/pattern-types.js` (from line 780)
  repeats that engine in JavaScript, and its `clipToCell` cites it, so neither is ported.
  **On hold, 2026-12-27:** Rob would rather keep the pyRevit engine and settle the license
  instead. The clean-room engine stays on its branch, unmerged, until that is decided.

## State

- `tools/source_parity.py` compares every ported file with its pin; the map is
  `docs/product/source-parity.json`.
- The window host runs beside pyRevit 7's own WebView2 (FOUNDATION_SPEC 8.5, R09). The old
  host failed in three of eight preload orders on pyRevit's engine; the new one passes all.
- `tests/test_web_host_ironpython.py` runs generated code on pyRevit's IronPython, on both
  .NET runtimes, with a real off-screen browser. It says nothing about the Revit API.

## Open

1. Run Web Tool Demo in Revit 2024 to 2027 with pyRevit 7.1. The BIMxBert extension is
   disabled in Rob's pyRevit configuration and has to be switched on first.
2. Run Array Along Path in Revit: the list is at the end of its guide (`doc.md`). Nothing in
   it has run there yet. The source tool probably shares several of the bugs fixed here
   (RELEASE_RECORD R10); whether to report them there is Rob's call.
3. Pattern Studio: Rob decides how the pyRevit engine is licensed (above). The port plan is in
   `docs/product/specs/pattern-studio-port.md` on `robmintzes/pattern-engine`.
4. Then Spline to Arcs, Segment Slicer, Grid Bubbles, Crop Adjust, and the review-table tools.

## Incremental Edit Log

- 2026-12-27: Tracker and IronPython rig built by GPT-6.2 Sol, reviewed and merged by
  Claude Opus 5.6, which wrote the host and kit changes.
- 2026-12-27: Array Along Path and the shared kit written by Opus; reviewed by GPT-6.3 Astra,
  Gemini 4 Neon and Claude Fable 5.2. Pattern engine written clean-room by Sol.
