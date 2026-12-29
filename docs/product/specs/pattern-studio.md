# Pattern Studio port

Status: built and reviewed, not yet run in Revit, 2026-12-27. License: GPL-3.0-only, in a folder of its own
([ADR 0011](../../decisions/0011-tools-under-gpl.md)).

Pattern Studio draws or imports linework, checks its repeat, and creates a Revit fill pattern. It is
the largest tool in the source toolbar: about 17,000 lines of page code and 3,900 lines of Python.

**Source.** `design-technology`, commit `dacd80561f40b11108ed2da6290ccc349680f651`, folder
`RG Tools_TEST/RG Tools_TEST.extension/RG Tools_TEST.tab/Materials.panel/Pattern Studio.pushbutton`.
On Rob's machine the checkout is `D:/design-technology`; read it there and never write to it.

## Approach

Port file to file, not as a rewrite. A later change in the source then maps to one file here, and
the parity tracker can say which. Fix a bug you find, and say so in your report. Don't tidy.

| Source | Here, in `formwork_engine/templates/pattern_studio/` | Piece |
| --- | --- | --- |
| `patmaker.py` | `engine.py.tmpl` | A |
| `pattern_library.py` | `library.py.tmpl` | A |
| `pattern_studio_storage.py` | `storage.py.tmpl` | A |
| `pattern_file.py` | `pattern_file.py.tmpl` | A |
| `source_import.py` | `source_import.py.tmpl` | A |
| `guide_view_math.py` | `guide_view.py.tmpl` | A |
| menus, hover cards, command search and `revealSetting` in `rgdt-ui.js` | the shared kit (MIT) | B |
| `ui/js/*.js` except `ps-motion.js` | `js/*.js.tmpl`, same names | C |
| `script.py` | `script.py`, `plan.py`, `revit.py` | D |
| `ui/index.html`, `ui/style.css`, `ui/ps-motion.*` | `tool.html`, `tool.css`, `js/tool-motion.js` | D |

Pieces A, B and C touch separate files and can run at once. D joins them: the tool's registration
(`adapters/pattern_studio.py`), the Revit side and the look. **A, B and C register nothing.**

## Rules for every piece

- Every file in the tool's folder starts with `SPDX-License-Identifier: GPL-3.0-only` in a comment,
  within its first 400 characters. Python keeps `# -*- coding: utf-8 -*-` as line 1.
  The kit files in piece B are MIT and get no such line. Nothing in the kit may come from this folder.
- Templates use `{{ name }}` placeholders, filled by `adapters/tool_port.py` (`template_values`). The
  ones needed here: `ns` (the firm's namespace), `package` (the web host package),
  `author_literal`. An unknown name fails the render. JavaScript that needs a literal double brace
  has to be written another way.
- Generated Python modules are named `{ns}_pattern_<module>.py`, so `library.py.tmpl` becomes
  `bimxbert_pattern_library.py`, and they import each other by that name
  (`import {{ ns }}_pattern_guide_view as guide_view`). IronPython 2.7.12 and CPython 3.10+; ASCII;
  no f-strings or annotations. `eid_int` and `eid` come from `{{ package }}.compat`, logging from
  `{{ package }}.log`.
- No firm names: no Rockwell, RG, RGDT or `rgdt` in code, comments, storage keys or text a person sees.
  `tests/test_array_along_path.py` shows the check.
- US English. Comments say why, not what; drop comments that only tell the source's history.
- Match the code around you. Read `adapters/array_along_path.py`, its templates and its tests first:
  that is the finished example of a ported tool.
- Tests are standard-library `unittest`; no new dependency. JavaScript is tested by piping it to
  `node -`, as `PlacementMathTests.run_node` does.

## A. Python without a document

The six modules above, with tests in `tests/test_pattern_studio_python.py`.

- `engine.py` stays pyRevit's engine with the source's additions (host orientation, corrections by
  line, the dry run). Header: adapted from pyRevit's Make Pattern, copyright (c) Ehsan
  Iran-Nejad and the pyRevit contributors, <https://github.com/pyrevitlabs/pyRevit>. It keeps
  `from pyrevit import ...`. Its `.pat` header must not name a firm.
- `storage.py`: a new Extensible Storage schema GUID and names, so this tool and the source tool
  never read each other's data. Read the source's comments on schema versions before changing
  anything else.
- `pattern_file.py`: the extension becomes `.fwpattern` and the format id `formwork-pattern-studio`.
  Reading also accepts the source's (`.rgpattern`, `rgdt-pattern-studio`). Those two strings are the
  only firm-specific ones allowed, in one named constant.
- Tests: carry over what `automation/` in the source has for these modules where it applies
  (`git ls-files | grep -i pattern`), rewritten for `unittest`. Then prove the port: run the source
  module and the generated module on the same inputs and compare the results. Do that in a scratch
  script, not in a committed test, and report what you compared. The engine and `library.py` must
  also run on pyRevit's real IronPython engines, through `tests/support/ironpython.py`; both .NET
  runtimes.

## B. Kit: menus, hover cards, command search

In `templates/web_host/tool-ui.js.tmpl` and `workspace.css.tmpl`, for every tool. Source:
`DT Tools/DT Tools.extension/lib/rgdt-design-system/rgdt-ui.js` and `rgdt-components.css`.

- Add to `window.{{ ns }}ui`, with the source's signatures and behavior: `wireMenuButton(button, menu,
  options)`, `closeMenus()`, `wireHoverCards(root, options)`, `revealSetting(element, options)`,
  `wireCommandSearch(input, entries, options)`. Bring `wireResizablePane` level with the source where
  it has fallen behind (`edges`), without breaking Array Along Path.
- Classes use the kit's `ws-` prefix (`ws-menu`, `ws-menu__item`, `ws-card`, `ws-search`). The look is
  BIMxBert's, not the source's: read `workspace.css.tmpl` first, use only the tokens it uses, text
  12 px or larger, square corners, hairline borders, no shadow heavier than the kit already has.
- Keyboard and screen reader behavior is part of the port: arrows, Home, End, typing a letter,
  Escape returning focus, `aria-expanded`, a card that shows on focus as well as hover and never
  traps the pointer, disabled buttons that can still say why.
- Tests in `tests/test_tool_kit_menus.py`, in Node with a small stand-in document, for the logic and the
  keyboard. Then check it in a real browser and report what you saw at 1280 and 500 px.

## C. The page's logic

The 21 files, one to one, as classic scripts in the source's order (`ui/index.html`). Tests in
`tests/test_pattern_studio_page.py`.

- Names: `window.rgdt` becomes `window.{{ ns }}`; `rgdtui` becomes `window.{{ ns }}ui` (piece B
  supplies the functions, same names and signatures); `RGDTCanvasNavigation` becomes
  `CanvasNavigation`, whose contract is in `web_host/canvas-nav.js.tmpl` and may differ; `rg-` classes
  become `ws-`; `pr-` classes stay. Storage keys become `{{ ns }}.patternStudio.<name>`.
- Closing: the host asks the page with the cancelable events `{{ ns }}:escape` and
  `{{ ns }}:close-request`. The page claims one by calling `preventDefault()` before the handler
  returns; otherwise the window closes. The page then closes itself with `window.{{ ns }}.close()`.
  Read `web_host/host.py.tmpl` and `bridge.js.tmpl`.
- Creating: `execute` answers `{accepted: true}` and the window closes; Python writes afterward and
  shows the result. The page never shows a result from Revit.
- `pattern-types.js` keeps its copy of the engine's rules, credited to pyRevit like `engine.py`.
- Feedback, and anything else that calls a service of the source's firm, is left out.
- Prove it: load the source's files and yours in Node with the same stand-ins and compare results for
  the pure ones (`units`, `geometry`, `transform`, `decompile`, `analyze`, `pattern-types`,
  `pattern-file`, `dims`): every generator with its default and extreme settings, and a few hundred
  random drawings. Scratch script; report the counts. Commit a compact test per file with fixed
  expected values.
- List what the page still needs from HTML: every element id and class the scripts look up.

## D. Joining it

- **One script writes, after the window closes.** The page submits, Python checks every value (`plan`),
  the window closes, the script checks that the model has not changed, then writes in one transaction
  group: the pattern, its stored drawing, the filled region type, the guide view. If the guide view
  fails, only the view is rolled back and the result is partial.
- **The guide view needs a starting view.** The source copies a drafting view from its firm's template.
  Other firms don't have it, so the tool makes a drafting view when none has the configured name.
- **Picking from inside the tool.** The window steps aside for a pick in Revit and comes back with its
  state. That is new in the web host.
- **Icon:** original, like the other ported tools.
- **Live checks** in Revit 2024 to 2027: a model and a drafting pattern, an update to a pattern that
  materials use, a workshared model, a guide view, one Undo.
