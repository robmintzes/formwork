# Source parity and tool ports

Branches: `robmintzes/source-parity` (foundation), then
`robmintzes/workspace-kit-array` (shared kit and Array Along Path), stacked on it.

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
  someone who has not read either copy.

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
2. Finish the second branch: shared workspace kit, then Array Along Path.
3. Next tools, in order: Pattern Studio, Spline to Arcs, Segment Slicer, Grid Bubbles,
   Crop Adjust, then the review-table tools.

## Incremental Edit Log

- 2026-12-27: Tracker and IronPython rig built by GPT-6.2 Sol, reviewed and merged by
  Claude Opus 5.6, which wrote the host and kit changes.
