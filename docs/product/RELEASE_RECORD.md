# Release record - imported material

Every item that entered this repository from outside its own authored code.
Updated December 27, 2026 (America/New_York). See
[ADR 0005](../decisions/0005-source-extraction-and-assets.md).

[Source parity](source-parity.json) maps the ports from R05 on to their pinned
source commits and Formwork templates. From the Formwork root, run
`python tools/source_parity.py --source PATH --ref origin/main` against a local
`design-technology` checkout (omit `--ref` to use its `HEAD`). Update a pin only
after the corresponding port has been updated.

## R01 - BIMxBert marks (profiles/bimxbert/assets/*.svg)

- **Source:** `BIMxBert Design System (1).zip`, supplied by Rob Mintzes;
  ZIP SHA-256 `A14229EA785966CFB3C36D44CDA120F7F03577CFB282478DA58A9C0A301956E3`.
  Authored by Rob Mintzes with Claude Design.
- **Selected files and original SHA-256:**

  | Original | SHA-256 | Imported as |
  | --- | --- | --- |
  | `exports/illustrator/BIMxBert-wordmark-light.svg` | `e99892184f402a75b27075b17579e408371020953f79b5a1690b9c45993a7102` | `wordmark-light.svg` |
  | `exports/illustrator/BIMxBert-wordmark-inverse.svg` | `7ae94f8091610a941fd6ed57118678ccaeec35c6635d0afe90e01d98edce3579` | `wordmark-inverse.svg` |
  | `exports/illustrator/BIMxBert-symbol-light.svg` | `6ec58242e91ad13ae3a05f43742ae804767398d3739f7762d325a084f7075e56` | `symbol-light.svg` |
  | `exports/illustrator/BIMxBert-symbol-inverse.svg` | `3d6e4948adda0663ce291abab0c869d5cf30bd26ae1b03478531a88bc3fee2d2` | `symbol-inverse.svg` |

- **Changes:** removed the embedded `<metadata>` C2PA/Content Credentials
  manifest and its namespace declaration; paths and fills unchanged. PNG
  variants were rasterized from the cleaned SVGs with headless Microsoft Edge
  (wordmark 480x202, symbol 240x160, transparent background).
- **Release scope / license:** Rob's own brand, approved for this public
  repository on 2026-09-30. **Not MIT-licensed**; see
  `profiles/bimxbert/NOTICE-brand.md`.
- **Verification:** well-formed XML; engine SVG safety checks pass; rendered in
  browser and native WPF specimens.

## R02 - BIMxBert token values (profiles/bimxbert/tokens.tokens.json)

- **Source:** same ZIP, `themes/bimxbert.css` and `tokens/scale.css` (values
  only: neutral and brand ramps, status colors, type scale, spacing).
- **Changes:** transcribed into DTCG 2025.10 structured data; semantic roles
  re-mapped to the foundation contract (`color.action.*` added). WPF and CSS
  now share one value per token (the export's WPF dictionary was 2 DIP smaller).
- **License:** factual values from Rob's design system; covered by the
  repository MIT license as data, while the BIMxBert brand itself remains
  reserved.

## R03 - Fonts (profiles/bimxbert/fonts/)

Downloaded 2026-09-30 with Rob's approval. All SIL Open Font License 1.1.

| Family | Source | Files (SHA-256) |
| --- | --- | --- |
| Barlow Condensed | `https://raw.githubusercontent.com/google/fonts/main/ofl/barlowcondensed/` | Medium `262bd143292ce479ee0cd09a42b47ab173fca8e9c6eb5ed0b5c8a845bc371d17`; SemiBold `7b619d14bc2327509a9ef32b0890f709626f7ecc9ff61191c2a4314c5499d2d9`; OFL.txt `186d750eb496a4c17a76385f82be6aea2ac1cf2de074a811d63786cf374ea73f` |
| Geist | `https://github.com/vercel/geist-font/releases/download/v1.7.2/geist-font-v1.7.2.zip` (zip SHA-256 `7fc800d2ac6b92844895196e5041aca55d814c15db70c44f79b3b83ab82b04e2`) | Regular `5c8968eafb98a4c4f47033daf29e38e284a6f2a82eb017d171ab040fe7c4b615`; Medium `0090e004725f6f64b841715b4167920580f883fcf9b67fc6d744089103fec101`; SemiBold `612ec98df33935354f39e81e54101656961ab6e5549f64b63eb57868ba7bab8d`; OFL.txt `c683bfbcc7e087f5d37a54ef628f10387c451a83ddc459b151403a164ac46c90` |
| Geist Mono | same release zip | Regular `42d8ad2e610238e64e8abfcde3037c63f7850a73928742b7ab7229d897bcb155`; Medium `90b15711dc3779b2e64e8aff5228154dd019a90bce4947549c4a8a8a43f2ac25`; OFL.txt (same text as Geist) |

- **Changes:** none (static TTF instances copied byte-for-byte).
- **Verification:** typographic family names read from the `name` table
  (`Barlow Condensed`, `Geist`, `Geist Mono`); fonts resolve offline in
  headless Edge and in native WPF via relative font URIs.

## R04 - Quillmoor Studio profile (profiles/quillmoor/)

Independently authored for this repository on 2026-09-30; fictional firm, no
external source. Marks are simple vector drawings plus SVG text set in
Georgia (a system font, not packaged). MIT with the rest of the repository.

## R05 - Rockwell tool UI kit (`ui-kit` surface)

Ported 2026-09-30 under Rob Mintzes's scoped permission (ADR 0005). Rob authored
the source. Written into `formwork_engine/adapters/ui_kit.py`,
`formwork_engine/adapters/wpf_common.py`, and `formwork_engine/templates/ui_kit/`.

- **Source repository:** Rockwell Group `design-technology`, commit
  `96fbafeada60d3c62b632b8d8014242cb9ef2fd9` (working tree had only untracked
  files; none of the sources below were modified).
- **Source files used** (paths below `DT Tools/DT Tools.extension/` unless
  noted; SHA-256):

  | Source file | SHA-256 | Became |
  | --- | --- | --- |
  | `lib/rgdt_ui/bootstrap.py` | `284800bc20af95ecc9a7fdc3e6ca604ccf6237d9d24ca8bc78427d74e10780fb` | `bootstrap.py` (rewritten, see below) |
  | `lib/rgdt_ui/result_model.py` | `1ee754afa56bcc44c4fe52ed1f9c2ea3ce6b382c26200bb0d6bacc27ff149a19` | `result_model.py` (near-verbatim) |
  | `lib/rgdt_ui/result_dialog.py` | `6f0ffeb17914af22de4a22b98eb4e54d3921f0ec92abc94761b7daee54ec73d1` | `result_dialog.py` |
  | `lib/rgdt_ui/RgdtResultDialog.xaml` | `2fa4fd09a4c9c816c0f40849a45ca8b0f590bfeafa1ed785bfb6ea84b28b7bc8` | `ResultDialog.xaml` |
  | `lib/rgdt_ui/chooser_dialog.py` | `bf8c2c33af703dfc87a46f68878d49dc0a418eebbc33cd78a3cccb62a88813a3` | `chooser_dialog.py` (`normalize_options` unchanged in behavior) |
  | `lib/rgdt_ui/RgdtChooserDialog.xaml` | `6b4ae684b4d0e3f2f36c3e90ffcb165afcc4b3b6ab1dd80365eda31b6bab77d4` | `ChooserDialog.xaml` |
  | `DT Tools.tab/Template.panel/Match Extents.pushbutton/selection_dialog.py` | `9475133c1abc6356076486967f910cb22d01a8e0d1118eb1e686e6092c95146e` | `selection_dialog.py` (generalized to M2-lite) |
  | `DT Tools.tab/Template.panel/Match Extents.pushbutton/RgdtSelectionDialog.xaml` | `0346fbc172a26f54781cd82746b561444aa9165aad3b8385d390c26c7f2dd8a3` | `SelectionDialog.xaml` |
  | `lib/rgdt_ui/RGDT.Icons.xaml` | `baea07c9c3aa08eca71b7f1328425a634774d2cd266554385f22aeff2a96e7e7` | `Icons.xaml` (geometry unchanged, re-keyed) |
  | `lib/rgdt_ui/RGDT.Controls.xaml` | `e9811a1c44221fe8b69109f51acc45b8b149c0f0872dfd06bb8454a5cfe451a8` | extra styles in `Controls.xaml` (subset, re-derived from tokens) |
  | `lib/rgdt_ui/RGDT.Theme.Light.xaml` | `f49bedee592643aba96fe33119f19f4274d293baaa7eb71ac61b95846441d78c` | structure only; values come from the firm's tokens |
  | `lib/rgdt_ui/tests/test_result_model.py`, `test_chooser_dialog_contract.py`, `test_result_dialog_contract.py` | `7330e234...`, `4301c023...`, `5e88d552...` | concepts adapted into the generated `test_ui_kit_contract.py` and `tests/test_ui_kit_surface.py` |
  | repository `docs/design/rgdt/tool-ui-modules.md`, `component-recipes.md` | `caa46c29...`, `9b83f701...` | module families, size classes, button order, usage-badge wording, transaction rule |

- **Neutralization and rewrites:**
  - `Rgdt`/`rgdt`/`RGDT` identifiers became the firm namespace: XAML keys use
    `pascal(technical.namespace)` (`<Ns>.Titlebar`, `<Ns>.Color.Surface.Default`),
    the Python package is `technical.namespace + "_ui"`. Window and class names
    lost the prefix (`ResultDialog`, `ChooserDialog`, `SelectionDialog`).
  - The source's flat token names (`SurfaceDefault`, `TextPrimary`, `FsBody`) are
    replaced by the foundation's generated token keys; the source's hand-written
    light theme is gone. Controls reuse the specimen's styles and shape rules
    (`wpf_common`), so appearance choices (button shape and fill, badge style,
    label case) drive the dialogs.
  - Font registration (`register_fonts`, a shared fonts folder outside the
    extension) is replaced by relative font URIs in `Theme.xaml` resolved through
    the parser's `BaseUri`; packaged fonts are copied into the extension.
  - Titlebar mark: the source's vector initial mark is replaced by the firm's
    packaged `symbol-inverse.png`, set from `bootstrap.set_brand_mark`.
  - Implicit-relative imports became package-qualified imports with
    `from __future__ import absolute_import`; the `ModuleNotFoundError` guard in
    the package `__init__` was removed (Python 3 only name); the package imports
    nothing that needs WPF.
  - The result dialog honors its countdown only for the `one-time` usage; the
    selector gained `tool_name`, `eyebrow` and `usage` arguments in place of
    hard-coded Match Extents text and uses one list model for single and multi
    selection; every dynamic caption goes through label-case helpers.
  - New: control families not in the specimen (callouts, progress, steps, stat
    tiles, hairline, section) re-expressed against firm tokens; the demo button,
    its docs and icons; the generated contract test.
- **Exclusions:** IvyPresto, Proxima Nova, Auger Mono, Cartograph (Adobe or
  office-licensed); Rockwell and RGDT names, logos, the initial-mark vector, the
  wordmark and brand-header XAML; the WebView2 host package (`rgdt_web`) and its
  DLLs (deferred, backlog B20); internal paths and deployment destinations;
  project and client data and fixtures; `check_theme.py` (a source-repo linter
  for its own theme keys).
- **License notice:** `RGDT.Icons.xaml` carried Lucide geometry. Lucide is ISC
  (portions MIT from Feather); the license texts live in
  `formwork_engine/resources/LUCIDE_LICENSE.txt` and are added to every
  workspace's `THIRD_PARTY_NOTICES.md` when `ui-kit` is enabled. Code is MIT with
  the rest of the repository.
- **Verification:** `tests/test_ui_kit_surface.py` (key resolution against the
  generated dictionaries, typo-catching negative test, no source names in any
  generated kit file, IronPython syntax guard, stubbed import of every module,
  foundation validators, repeat render is a no-op, appearance propagation) and
  the generated `test_ui_kit_contract.py` in both profiles. Native WPF renders of
  every dialog and a control gallery for both profiles are in
  `docs/verification/foundation-generator/ui-kit-*.png` (packaged Barlow
  Condensed, Geist and Geist Mono resolved through the `BaseUri` mechanism;
  Quillmoor uses system fonts). **Not run in Revit/pyRevit**: `WPFWindow`
  loading, `clr` references, event handlers and `Window.GetWindow(...).DragMove()`
  are unverified there.

## R06 - Rockwell web tool host (`web-host` surface)

Ported 2026-10-01 under Rob Mintzes's scoped permission (ADR 0005). Rob authored
the source. Written into `formwork_engine/adapters/web_host.py` and
`formwork_engine/templates/web_host/`.

- **Source repository:** Rockwell Group `design-technology`, commit
  `96fbafeada60d3c62b632b8d8014242cb9ef2fd9` (the working tree had untracked files
  only; none of the sources below were modified).
- **Source files used** (paths below `DT Tools/DT Tools.extension/lib/` unless noted;
  SHA-256):

  | Source file | SHA-256 | Became |
  | --- | --- | --- |
  | `rgdt_web/bridge.py` | `5bfe4875148f10679c1d1a65c7b5983c3c3314f0fbd52de39efa770039a82cab` | `bridge.py` (text and byte hardening kept; envelope no longer carries a traceback; request validation, `on_error` callback) |
  | `rgdt_web/session.py` | `53ee021c56c7140ff11c05aee72320950853577dba121bcbeb16efc937ef34b5` | `session.py` (`ToolSession`; same chunking and result shape; comments reduced to the corrected threading statement) |
  | `rgdt_web/log.py` | `3e0ca559b5f3970f8661ad87cea5281375122cf3aea0bb0678d21ecf2898f303` | `log.py` (firm-namespaced folder; truncation instead of rename and delete) |
  | `rgdt_web/RgdtWebView.py` | `1e7b030faf6009d895d79e2614891f35e05e4ac76ff7e51b00aeccc1de0bdef7` | `host.py` (rewritten, see below) |
  | `rgdt_web/RgdtWebViewShell.xaml` | `a87f5b28c208c65a3ebb1cd788076b258d6f5e16c5553fa8b6f8e5c3363ff7f1` | `ShellWindow.xaml` |
  | `rgdt_web/assets/rgdt-bridge.js` | `291cbbaeef3bc11e8bacc5a0dbeb47b1b1d5ff6bab7b18b45cf37bda5be6650b` | `assets/bridge.js` (plain-browser detection, positional arguments, no traceback field) |
  | `rgdt_web/__init__.py` | `da723f88edad86c296ce866098f87b046bb889e2dd16d136b6f53c584432b5b4` | concept only: the package `__init__` loads nothing instead of swallowing an import error |
  | `rgdt_web/dlls/README.md` | `c7d8b1317c7d478df501d4e1c879bf2c5441b266c8c714a06d68436bd8062ca5` | read for the reasons the source vendors wrappers; nothing copied (see section 8.5) |
  | `rg_compat.py` | `1f10f0e7c21c81f575188d915607e699258303dd5917dc3506a191607c76a503` | `compat.py` (`eid_int`, `eid`, near-verbatim) |
  | `rgdt-design-system/rgdt-ui.js` | `3311076af50ebfd10461a136e7791c65a899565b8dd2dee885547ef762dabbc3` | `assets/tool-ui.js` (lifecycle state, progress, copy, countdown, `primaryAction`, usage badge; the rest not ported) |
  | `rgdt-design-system/rgdt-components.css` | `d30c76c9674f700c3608306460a520df88a1682fc0ca9768144723994b6e95b2` | structure and class roles only; `assets/tool.css` is re-derived from the firm's tokens |
  | `rgdt-design-system/specimens/m5-report.html`, `m5_report_host.py` | `abd8e7bcfef071ebcf3ba59a0423d63b5118a8e8637bb89438a60e0d2ecf877a`, `e138e93d1812dec03dca7d84ad6741436c1d176689ad352cb773e75633def303` | layout and behavior of the report console (`tool.html`, `tool.js`); none of its fake data or text |
  | `DT Tools.tab/Template.panel/View Templates.pulldown/CopyViewTemplateSettings.pushbutton/script.py` | `3b7681d5dac3ee748da34c08c968b84ca2d9e74e09426656005c56b95929e345` | the `init_data` and window-subclass pattern only; its write behavior is not ported |
  | `rgdt_web/external_event.py` | `111198d09633697364472e3133bf2ceef6a99d0e5efbf2b1f37bf4c1294374ec` | read; not ported (no picks or worker threads in the demo) |
  | repository `docs/design/rgdt/tool-ui-modules.md` | `caa46c296cdc5d203efdd6560aa6969e72b05b3cff83e45792cf4237c01bcc98` | module families, size classes, action-row order, lifecycle states, button morph, platform rubric |

- **Neutralization and rewrites:**
  - `Rgdt`/`rgdt`/`rg-` identifiers became the firm namespace: Python package
    `technical.namespace + "_web"`, JavaScript globals `window.<namespace>` and
    `window.<namespace>ui`, custom properties `--<namespace>-*`, log folder
    `%LOCALAPPDATA%\<namespace>\`. Class and file names lost the prefix (`WebToolWindow`,
    `ShellWindow.xaml`, `bridge.js`, `tool-ui.js`, `tool.css`); CSS classes are unprefixed
    (`.tool-header`, `.step`, `.metrics`, `.tbl`, `.log`, with the shared `.btn` and `.badge`).
  - The source's `rgdt.local` and `rgdt-assets.local` virtual hosts became
    `<namespace>-tool.test` and `<namespace>-assets.test`. The source mapped the design
    system folder and the assets folder and navigated tools as `file:///`; the host maps
    the tool's own folder and the package assets folder and navigates to `https://`, and
    refuses every other address.
  - `host.py` is a rewrite, not an edit. The vendored-DLL selection, shadow cache,
    broken-SDK pin table and `PATH` change are gone (the host uses Revit's own assemblies
    and creates the WebView2 environment itself, section 8.5). New: the navigation,
    new-window, download and permission policy, a source check on incoming messages, a
    fail-closed policy attach, the per-Core-version data folder, `WebView2HostError`,
    assembly search in `webview2_support.py`. Kept: the modeless window pumped by a
    `DispatcherFrame`, `show_dialog` redirected to `show`, Escape closing the window, one
    guarded reload after a renderer failure, the pre-initialization message queue and the
    initialization watchdog (message text rewritten).
  - The source's shared design-system fonts and Adobe typefaces are replaced by the
    firm's packaged fonts, resolved through `tool.css`.
  - Inline `style`, `onclick` and `onerror` fallbacks in the source pages are gone; the
    page loads scripts and styles by URL under a strict CSP meta tag.
  - New: the `Web Tool Demo` button (script, page, icons, document) and its spec entry;
    `webview2_support.py` and the log, bridge and session tests.
- **Exclusions:** every WebView2 binary (`rgdt_web/dlls/`, including the vendored Wpf,
  Core and `WebView2Loader.dll` folders, none copied, none downloaded); IvyPresto,
  Proxima Nova, Auger Mono, Cartograph (Adobe or office-licensed) and the design-system
  font folder; Rockwell and RGDT names, wordmarks, initial marks and logos; internal
  paths (`G:\...`, `D:\design-technology`) and the `%LOCALAPPDATA%\RGDT` folders (a
  firm-namespaced folder replaces them); project and client data, including the
  specimen's fake sheet paths; Lucide icon geometry (the usage badge is text only);
  the picking primitives, `external_event.py`, the page close-guard, `rgUI` motion
  primitives, `gate` and the grouped check list.
- **License notice:** nothing third-party was added: no Lucide geometry, no vendored
  binary. Code is MIT with the rest of the repository.
- **Verification:** `tests/test_web_host_surface.py` (both profiles generated; pure
  modules imported under CPython and exercised: dispatch, unknown method, exceptions as
  message-only envelopes, non-ASCII round trip, chunking and cancel, log, assembly search
  and navigation policy; generated files checked for external URLs, inline code, foreign
  names and ASCII; design assertions on `host.py`; `bridge.js` and `tool-ui.js` run
  against stubs in Node; Core, Wpf and a native loader found in every installed Revit
  2024 or later; foundation validators; repeat render is a no-op; fragment byte-identical
  without the surface). The page was rendered in headless Edge with a stub bridge for both
  profiles. Offline inspection of the Revit 2024-2027 WebView2 files is recorded in
  section 8.5. **Not run in Revit/pyRevit**: no WebView2 window has been opened, the host
  class has not been imported under IronPython, and the IronPython delegate conversions
  and the WebView2 policy handlers are unverified there.

## R07 - Array Along Path and native motion pilot (2026-10-02)

- **Authorization:** Rob explicitly requested this tool's port and BIMxBert
  reskin on 2026-10-02; scoped source permission remains ADR 0005.
- **Source checkout:** `design-technology`, commit
  `538006ac3747d65ffdcd773cb7466ec229c36f61`; tool path
  `RG Tools/RG_Tools.extension/RG_Tools.tab/Elements.panel/Array Along Path.pushbutton`.
  The RG Tools_TEST copies had identical hashes at extraction.
- **Source files / SHA-256:**
  - `script.py`: `84025e2fdfd54e5d96b097130a48f0f021a6d5dc165ba24988f083a8a5b3c398`
  - `array_along_path_ui.html`: `3cbd30c0d4205e17aebedceb6b36fa7c643b24ec3a854dcb967028b0a0c370e1`
- **Kept:** curve chaining/reversal/tessellation, plan outline extraction,
  mesh hulls, nested geometry collection, seeded preview math, camera/grid,
  source-relative rotation, hover/pin inspector, synthetic chair demo.
- **Rewritten:** selection uses local Revit selection filters and silent Escape;
  geometry is read before the HTML opens; browser callbacks submit plain data
  only. Copy/rotate runs after window closure, checks transaction start/commit
  status, rolls back on errors, and uses a failure preprocessor. Source/context
  changes reject a stale preview. A bounded Python plan validator rejects
  non-finite coordinates and excessive counts. Actual copied source IDs are
  identified among dependents. The preview excludes source-anchor duplicates.
  The markup revision counts new copies, displays the original at its fixed
  actual anchor, and supports an adjustable count-slider maximum. Count mode
  includes the first offset copy; only actual source overlaps are excluded.
  Result text reports readable placement settings instead of an internal dictionary.
- **New:** opt-in generator adapter, default BIMxBert activation, generated
  Elements panel spec, original 32px icons, independent tool guide, CSP without
  inline scripts/styles, generated firm theme/assets, responsive/resizable panes,
  keyboard inspection, motion toggle, contextual animations and native path reveal.
- **Excluded:** source icons, commercial fonts, marks, internal deployment
  bootstrap, `rg_select`, `rgdt_web`, `rgdt_ui`, vendor binaries and npm packages.
  The existing generated WebView2 host supplies the WPF window and bridge.
- **Verification:** `tests/test_array_along_path.py` covers two-profile generation,
  workspace/spec alignment, repeat render, dependency validation, seeded preview
  math/count cap/anchor exclusion, bounded payloads, commit and rollback with mocks.
  Real Edge browser review at 1280/768/390 covers controls, invalid input, scatter,
  simulation, keyboard pane sizing, motion and reduced motion. Local BIMxBert
  sandbox generated and statically validated. Rob's subsequent screenshots show
  live committed runs; the revised count/guide behavior and Undo still require
  live verification. See the [handoff](../handoffs/array-along-path-motion-2026-10-02.md).

## R08 - Shared canvas selection guide (2026-10-02)

- **Authorization:** Rob requested the source guide-banner behavior for all
  relevant tools, styled to the target brand; scoped reuse remains ADR 0005.
- **Source checkout:** `design-technology`, commit
  `91fe7c7a3eaf4a5f5f6a02871dd166d91a4015df`.
- **References / SHA-256:**
  - `RG Tools/RGDT.lib/rg_select/banner.py`:
    `D119EC6B045EA3AF478F55A8E1AC0F944F314CE21D537FD19277C51CD930C73A`
  - `RG Tools/RGDT.lib/rg_select/banner.xaml`:
    `AE22BE09C3E5B77F85AA506582C699BD0C4BAE23CA06688F13961732DA2B35C0`
- **Adapted:** active-UIView rectangle docking and physical-pixel/DIP conversion.
  The source helper library is not a runtime dependency.
- **Rewritten:** firm-local XAML, packaged wordmark/font/token resources,
  light/inverse contrast against the canvas, lazy context-managed steps,
  Finish/Esc guidance, stock prompt-bar fallback and guaranteed cleanup on exit.
  Array Along Path wraps both native picks; generated authoring guidance requires
  the shared component for subsequent tools with native picks.
- **Excluded:** source marks, commercial fonts, theme values, deployment paths
  and unrelated picking helpers. Code is MIT with the repository; brand assets
  retain their existing notices.
- **Verification:** two-profile generation/resource checks and mocked lifecycle,
  cancellation, fallback, active-view and mixed-DPI docking tests. Native WPF
  screenshot execution was blocked by Cylance's PowerShell script policy.
  No native appearance or live Revit docking verification is claimed.

## R09 - Parity update: window host and UI kit (2026-12-27)

- **Authorization:** Rob asked on 2026-12-27 to keep the ported tools in step with their
  source; scoped reuse remains ADR 0005.
- **Source checkout:** `design-technology`, commit
  `dacd80561f40b11108ed2da6290ccc349680f651`. Per-file pins and the reasons for each
  difference are in [source-parity.json](source-parity.json).
- **Source files / SHA-256** (below `DT Tools/DT Tools.extension/lib/`):
  - `rgdt_web/RgdtWebView.py`: `b8d5092238ca39ce5b79871c3edaf8f983f530709d3a856ce9d25e5ac7c18a82`
  - `rgdt_web/RgdtWebViewShell.xaml`: `da2d15e9e12fc8f6097ebb4518634accf0b417d04c155a61ca12bc638f11a298`
  - `rgdt_web/log.py`: `c9136ad4a9b308e6b2d713b41ccebf0d3005674642c8580a69b72206f2f84fd3`
  - `rgdt_ui/result_dialog.py`: `6943e38a3319765510ee8b80adfd6ca25b17d2a17267d9938e3c1ed5bff6d567`
- **Ported:** environment types read from the live control, the options constructor chosen
  by its shortest form, `--edge-webview-unique-window-class`, browser profiles split by
  Revit year, the opening note, the page-first close and Escape requests (as the opt-in
  `guard_close`), diagnostics kept out of the pyRevit console, and no Copy log button when
  there is no log.
- **Different on purpose:** the source vendors WebView2 assemblies and takes the first
  loaded control by name. Formwork ships none, considers only Revit's own load context
  (pyRevit 7.1 keeps a private copy in another), proves that the control and its Core bind before creating anything, and
  creates the control in code. A guarded page has to take a close request; when nothing in it
  does, the window closes.
- **Excluded:** the vendored assemblies, the firm feedback form, the success animation
  and its artwork, the chip and resize-grip styles (no kit dialog uses them yet).
- **Verification:** see `tests/test_web_host_surface.py`, `tests/test_web_host_ironpython.py`
  and FOUNDATION_SPEC 8.5. The host before this update failed in three of eight preload
  orders on pyRevit's own engine: both on Revit 2024 with pyRevit 7 loaded, and Revit 2026
  after pyRevit 7.1 had opened its output window. After it, all eight pass. Not yet run
  inside Revit.

## R10 - Array Along Path parity and the shared workspace kit (2026-12-27)

- **Authorization:** Rob, 2026-12-27; scoped reuse remains ADR 0005.
- **Source checkout:** `design-technology`, commit
  `dacd80561f40b11108ed2da6290ccc349680f651`. The tool path and per-file notes are in
  [source-parity.json](source-parity.json) (entry R07).
- **Source files / SHA-256:**
  - `script.py`: `424ec4a814c5877f886da12e0fa391f1a97edc03949509879b1e1f578d7e9eea`
  - `aap_core.py`: `13422daaa95fd761831619d6c669e4157305fb5428221554e901838b6ce4d367`
  - `preview_frame.py`: `e1cf420374acf9b1395f27431d912bfe646ffa3bef41bb4fa977c8ac49b8ff69`
  - `array_along_path_ui.html`: `34c82c573f910393aed5f2b78e8780441239c7b60c0e4271f6dfea3f4ca92fee`
  - `rgdt-canvas-navigation.js`: `bb0037f273b8a03b9a2bb871d41e2a57f1b7ea44f52d7a91cc5e8b3a7f85dbb1`
  - `rgdt-ui.js` (pane resizer only): `8e8dfe5663c2a0504936697eb9b2098c223ff6022f99f49d00d52ab2252f2f22`
- **Fixed by this update:** copies turned and shifted wrong when the original sat partway
  along a curve. Rotation is now measured from the original's own spot, and its offset is
  carried in the path's frame.
- **Added:** walls as the path; hosted doors and windows created in the wall under each
  spot; skip, nudge and slide at wall joints; start from the original; project units; a
  preview turned the way the view is; a result that counts what Revit kept.
- **Kept from Formwork:** a count is of new copies; the fixed Original marker; the count
  slider's range; placement after the window closes, on a plan checked in Python; a stale
  model refuses the plan; the BIMxBert layout and wording.
- **Changed policy:** a Revit error no longer rolls the whole run back by itself. Revit's
  own dialog decides, as in the source, and the result reports copies it removed.
- **Corrected here, and probably still wrong in the source:** at a wall corner each face ran
  diagonally across the next wall, and walls drawn on a finish face got a false bridge between
  their centerlines; a closed loop got two copies at its seam; a path that crosses itself put the
  original, and existing doors, on the wrong wall; hosted copies went to the path's height, not
  the original's; a slanted wall's centerline moved sideways; spots in curtain and stacked walls
  looked valid; a slide could land on an existing door; materials were not copied; a value or a
  flip that Revit refused was reported as done.
- **Left as it is:** when no even spacing gives exactly the number asked for, because one spot
  always lands on the original, that spot is left out and the window says so.
- **Shared kit (new):** `workspace.css`, `motion.js`, `canvas-nav.js`, the pane resizer and
  segmented control in `tool-ui.js`, and `preview_frame.py`, all in the web host. Text sizes
  come from the brand's tokens, 12 px and up; the first port used 9 to 11 px.
- **Verification:** `tests/test_array_along_path.py` (the placement math in Node, the
  generated script against a stand-in Revit) and `tests/test_web_host_ironpython.py` (its
  Revit-free modules on pyRevit's engines). Browser review at 1280, 820 and 500 px in feet
  and millimeters, on lines, walls and doors. Reviewed by GPT-6.3 Astra and Gemini 4 Neon
  (placement and Revit behavior) and Claude Fable 5.2 (interface). **Not run in Revit.**

## R11 - Reload, and a license per tool (2026-12-27)

- **License:** GPL-3.0-only, for this tool's folder alone ([ADR 0011](../decisions/0011-tools-under-gpl.md)).
- **Authorization:** Rob, 2026-12-27.
- **Original:** pyRevit's Reload, copyright (c) Ehsan Iran-Nejad and the pyRevit contributors,
  <https://github.com/pyrevitlabs/pyRevit>, commit `aed6d68d1da71390d7e189dfa80a758109f8a944`.
- **By way of:** `design-technology`, commit `dacd80561f40b11108ed2da6290ccc349680f651`, `script.py`
  SHA-256 `4f149441ab006ee33b6e20f3fd01692a4466f02d5fd240c9a0db989f737bbe3d`.
- **Follows pyRevit where the two differ:** the current version records the session that
  `reload_pyrevit()` returns; the design-technology copy looks it up afterward, and also prints a
  diagnostic line that is not carried over.
- **Changes:** author, wording, and the light and dark icon, which is original.
- **License text:** `formwork_engine/resources/GPL-3.0-only.txt`, from pyRevit's `LICENSE.txt`.
- **Verification:** `tests/test_tool_licenses.py`. **Not run in Revit.**

## R12 - Pattern Studio (2026-12-27)

- **License:** GPL-3.0-only, for this tool's folder alone ([ADR 0011](../decisions/0011-tools-under-gpl.md)).
- **Authorization:** Rob, 2026-12-27.
- **Originals:** the pattern engine is pyRevit's Make Pattern, copyright (c) Ehsan Iran-Nejad and the
  pyRevit contributors, <https://github.com/pyrevitlabs/pyRevit>, with changes by Rob Mintzes. Part of
  `pattern-types.js` repeats its rules in JavaScript. The rest is Rob Mintzes's own work.
- **Source checkout:** `design-technology`, commit `dacd80561f40b11108ed2da6290ccc349680f651`. Every file and where
  it went is in [source-parity.json](source-parity.json) (entry R12). SHA-256 of the main ones:
  - `patmaker.py`: `f4e2ba673cadc2dd9e7d109e3f4a86676b1e4dac8e7b49e078d779017935f825`
  - `script.py`: `4ab9d38f0fc30ec8bee21e6bb1c88a7b0abdcd405aec48914980a98e76d3b37f`
  - `ui/index.html`: `f0cd81b1b11e042409b409b11c54a53fe843875fb384e53c0fee37b99c1b0274`
  - `ui/style.css`: `a9b0629961dc358bea4afef6c0df68118347f86fb40dc06969ae9a2ed2f7a5ea`
- **Kept:** the page's logic file for file, the engine, stored drawings, guide views, `.pat` reading and writing.
- **Changed:** nothing is written until the window has closed, and everything is one transaction group. A
  project without a `CUSTOM PATTERN + GUIDE` view gets a plain guide view instead of none. Lines the engine
  cannot repeat are a warning before the run, and a pattern Revit refuses gives its reason; the source wrote
  both to its log only. Pattern files are `.fwpattern`; `.rgpattern` files still open. Stored drawings use this
  tool's own schemas.
- **Fixed in the port:** a cell of 0.001 mm divided by zero; a pattern with a line grid almost at the origin lost its
  origin on saving; two planes in the same place could be taken for a repeat cell; "Choose an image first."
  could never appear.
- **Look:** the shared kit and the firm's tokens. The source's own token names are mapped in one block at the
  top of `tool.css`, so its layout rules stay comparable.
- **Icons:** the ribbon's line icons are from the source, which uses Lucide (ISC); the notice ships with the UI
  kit. The tool's own icon is original.
- **Shared kit (new):** menus, hover cards, command search, one helper for dialogs, the page's own question box in
  place of `confirm()`, one tab stop per toolbar, a window that steps aside for a pick in Revit, and one that
  never opens larger than the screen.
- **Verification:** `tests/test_pattern_studio_python.py`, `tests/test_pattern_studio_page.py`,
  `tests/test_pattern_studio_run.py`. While porting, source and port gave the same result on 835 Python cases and
  8,112 page cases, and the source's 581 browser tests passed against the port. Browser review at 1304 x 821 and
  984 x 601, the insides of the default and smallest windows. **Not run in Revit.**
- **Code review:** round one by GPT-6.3 Astra and Gemini 4 Neon, separately (31 findings, 29 accepted in full, one in
  part, one rejected). Round two by Claude Fable 5.2, because Astra had reached its usage limit (five findings, four
  accepted; the fifth concerned models marked by an earlier build, and there are none). The four last fixes have
  tests but no third review.
- **Interface review:** both rounds by Claude Fable 5.2. The second found seven defects; all are fixed, with one more
  found while fixing them (a pattern type picked in the search closed the picker it had opened). These fixes have
  tests and were checked in a browser, but had no third review.

## R13 - Copy Filters (2026-12-27)

- **License:** GPL-3.0-only, for this tool's folder alone ([ADR 0011](../decisions/0011-tools-under-gpl.md)).
- **Authorization:** Rob, 2026-12-27.
- **Originals:** the idea and the first version are EF-Tools' "ViewFilters: Copy to Another View", copyright (c) Erik
  Frits, <https://github.com/ErikFrits/EF-Tools> (GPL-3.0). Rob Mintzes rewrote the tool in October 2026. Compared line by
  line with Erik Frits's version 1.1, the rewrite shares its credit and version history and no code.
- **Source checkout:** `design-technology`, commit `dacd80561f40b11108ed2da6290ccc349680f651`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R13). SHA-256:
  - `script.py`: `e69a7633bf7aa47c51e9faaeb4e12a7603a1cacc4f240b98096ca7032cac51f4`
  - `copy_run.py`: `f4b37134e17a770ec19e5a940d6f90b18de89c8cb6541452ae96e8acb8cffae3`
  - `filters_revit.py`: `1971df375227125cae3cc7b2c3b53e010ec7a7b9057bce93cbac6bea35a79825`
  - `filters_section.py`: `f60b8be9df1105555907b72f16c3ff853c298f485264b4ad2e81dcaa19a603de`
  - `view_filters_copy.html`: `edfe284af73e071370f8cf2c4759cc67d336c6e946e9dc6bdbc14beb0ba6d976`
  - `inventory.py`: `6fdbce50ce0e2ab6aa8590ad9b4ee050d1cb0909c484591a03ad44f1d430cd06`
  - `planner.py`: `8352a07a5e8de55832a0a833c3e7e92a00242b7cef7fb4fb819dd794ce8f1b0e`
  - `runner.py`: `d4727f09a2130306e7de753ccef298780950ef51f93103f0a3f8ccb7a2e6f042`
  - `rgdt-template-tree.js`: `4a5c1ce981899dda0c9d374ae7581afd6c232cf88a59b7fd27673f1df72f2b79`
- **Kept:** the inventory, planner, runner, filter section and run report, file for file; the page's behavior and words;
  writing while the window is open, one template per transaction and per Undo step, with Stop between them.
- **Changed:** a run needs the source's filters (names, order and every setting of their look), and the views that use
  each template, to be as the page showed them; the source compared the plan alone. A template that is out of date with the central model is
  refused with a reason (it was rolled back without one). Commit always answers for good. A run is refused, or stops,
  while another document is active or the project is closed. Escape during a run is a Stop at once. A window that cannot
  step from template to template reports an error; the source then ran without a Stop.
- **Page:** the shared kit and the firm's tokens. A template's or view's name ticks its checkbox. The Activity drawer
  covers the work area, so focus cannot go behind it. Arrow keys move and Enter or Space chooses, everywhere.
- **Left out:** nothing a user sees. The source's in-run fallback without a dispatcher served its hosted tests only.
- **Verification:** `tests/test_copy_filters_plan.py`, `tests/test_copy_filters_run.py`, `tests/test_copy_filters_page.py`,
  and a real window in `tests/test_web_host_ironpython.py`. Source and port gave the same answers on 20,000 generated
  cases. The source passed its own checks in Revit 2024 and 2026. **The port has not been run in Revit.**
- **Code review:** round one by GPT-6.3 Astra and Gemini 4 Neon, separately, on the Python side (12 findings, 8
  different ones; six accepted, one in part, one rejected: borrowing every template from the central model before
  writing it). Round two by Astra (six findings, five accepted, one in part).
- **Interface review:** both rounds by Claude Fable 5.2 (nine findings, then five; all fixed). The fixes from both second
  rounds have tests but no third review.
- **Shared kit:** a scroll cancels a countdown to close, which is also announced; a divider with nowhere to go is hidden;
  the primary's countdown can be reset. The browser preview can run a tool's real Python over a stand-in for Revit.

## R14 - InPlace to Loadable (2026-12-27)

- **License:** GPL-3.0-only, for this tool's folder alone ([ADR 0011](../decisions/0011-tools-under-gpl.md)).
- **Authorization:** Rob, 2026-12-27.
- **Original:** pyChilizer's "InPlace to Loadable", copyright (c) Daria Ivanciucova,
  <https://github.com/ArchilizerLtd/pyChilizer> (GPL-3.0). Rob Mintzes gave it a window in 2025 and 2026. The method is
  still pyChilizer's: read the solids and lines, build a family around the bounding box's low corner, load it, place it.
- **Source checkout:** `design-technology`, commit `dacd80561f40b11108ed2da6290ccc349680f651`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R14). SHA-256:
  - `script.py`: `7953034d19fe71b911ca3dbac56e90aef52966e36a7beb008a23f9013f94a0ea`
  - `InPlaceToLoadable_UI.xaml`: `c6c9ba8e3559132386e41cc26290c2ef3a9d5b4a11a489df90bb0ab06d28bb49`
  - `pyChilizer InPlace to Loadable.py`: `437e79e02bba400a69bd81e47604e95404efb2ddb73394b5546feabc7c2d8a58`
- **Kept:** what is copied and how, the name `<project number>_<family>`, the original kept unless asked otherwise, one
  Undo step, and Edit family in the result.
- **Changed, because it could lose work:**
  - A family of any category with the chosen name now stops the run. The source looked only for placed Generic Models, and
    otherwise loaded over the project's own family.
  - An existing file is replaced only when the user agrees, and only after the conversion has worked. The source replaced it
    without asking, before it knew.
  - The original is deleted only when the new family has its volume, center, phases and workset, every line was copied, and
    nothing goes with it that the window did not list. The source deleted it once anything had been placed.
  - The new family is checked again after Revit has saved the change. If Revit moved or removed it, everything is taken back.
  - A failed run leaves no open family document, and nothing in the user's folder.
- **Changed, because it was wrong:** the new family is placed on a level, as Revit's documentation asks for a family of this
  kind, and then put where the original is; two solids in one subcategory no longer fail, nor does a solid in the family's own
  category; a full circle is copied; the new family gets the original's phases and workset, not the active view's; the
  template starts as the one for the original's category, or Generic Model in any of Revit's languages (it was the first in the
  list outside a metric English folder); a project number with a slash in it makes a usable name.
- **New in the window:** what will and won't be copied, what Revit deletes along with the original, and why Delete is
  unavailable (a group, another user, a newer version in the central model). A source in another design option is refused.
- **Left out:** nothing a user sees. The source's Ctrl+click diagnostics are the web kit's log here.
- **Verification:** `tests/test_inplace_to_loadable_run.py` and `tests/test_inplace_to_loadable_page.py` on a stand-in for
  Revit, and the run on pyRevit's IronPython on both .NET runtimes. The template rules were tried on every language folder of
  Revit 2024, 2026 and 2027. **The port has not been run in Revit.**
- **Code review:** round one by GPT-6.3 Astra and Gemini 4 Neon, separately (19 findings, 16 different ones, all accepted,
  one of them in part). Round two by Astra (six findings, all fixed).
- **Interface review:** both rounds by Claude Fable 5.2 (12 findings, then seven; all fixed). The fixes from both second
  rounds have tests but no third review.
- **Shared kit:** Escape closes an open list and no longer the window under it; a disabled segment is drawn as one; in a narrow
  window the action row no longer covers the field that has the keyboard; the side pane gets its width back when a narrow
  window is widened at once.

## R15 - Renumber Along Path (2026-12-28)

- **License:** GPL-3.0-only, for this tool's folder alone ([ADR 0011](../decisions/0011-tools-under-gpl.md)).
- **Authorization:** Rob, 2026-12-27.
- **Original:** pyChilizer's "Renumber by Spline" and "Renumber Viewports", copyright (c) Deyan Nenov,
  <https://github.com/ArchilizerLtd/pyChilizer> (GPL-3.0). Rob Mintzes rewrote them as one tool from July to October 2026.
  Projecting elements onto a drawn curve to order them is still pyChilizer's idea.
- **Source checkout:** `design-technology`, commit `dacd80561f40b11108ed2da6290ccc349680f651`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R15). SHA-256:
  - `script.py`: `f971f40793e8ddfd34bc5647729ab1d2323fa89590602aef262e00b3c0f73bfd`
  - `renumber_core.py`: `a2ef55b951f6868a497263bda66d5700ed5ddb2cc5ea31d9f37c6de2c93a8818`
  - `renumber_review.html`: `03dd3dcc8714582576b7b92cac4b4e07ec517393e1c64838ebddb77c41ad2786`
  - `rn-motion.js`: `3d0314fa89e6dc300af1b14694fa90bce074a3dec4b5203fb6cf626d3ddd18ef`
  - `rn-motion.css`: `f30b4b7ce41b12d8248a3c698c9f73ca4b879f281776f56698ad7ba7491eecb6`
- **Kept:** the picks and their order, both ways a path chooses viewports, polylines, numbers another viewport has being
  skipped, one numbering for each category, doors that take their room's number, the viewport layout, deleting the path,
  and one Undo step.
- **Changed, because it could lose work or write the wrong thing:**
  - Nothing is written if the project changed while the window was open, or if someone else is editing one of the elements.
  - Only the list that is on screen can run. The source made a new plan when the button was pressed.
  - Doors get their room's number, also when another of the room's parameters is written. The source gave them that value.
  - A letter is taken when any door of the room has it, one that can't be written among them, and a number that a door outside
    the run has is pointed out. Demolished doors and doors in secondary design options no longer come along.
  - A line is deleted only if it is a plain detail or model line that is not pinned, in a group, dimensioned, tagged or used by
    anything else. The source kept only pinned ones, and could delete a room boundary.
  - A parameter that a group's copies share is not offered for an element in a group.
  - "Everything it crosses" is exactly that. The source sampled the path, which could step over a corner, and counted a
    viewport up to 1/4 inch away.
  - In a section or an elevation, lines join as they look. The source ignored their height, and refused a vertical line.
  - An open arc is a path. The source refused every arc: it asked whether the arc's circle is cyclic, not whether the arc is
    closed.
  - An element past the end of one path no longer comes after one at the start of the next.
  - A legend on the path is passed over and stays where it is. The source refused the whole run.
  - Panel schedules are in the way of a layout, too.
  - A number that is right already is not written again, and the result lists what the project holds after the change, not
    what was asked for: numbers, places, deleted lines, and titles that now overlap something.
  - A category's own start that is no whole number is refused. The source quietly used 1.
  - Without a Number or Mark to write to, the user chooses. The source took the first text parameter there was.
  - Where an element falls along a path in a view is measured as the view shows it. The source measured in 3D, so lines at
    another height could change the order.
- **Changed, for other firms:** rooms, doors, and the Number and Mark parameters are found in any of Revit's languages; a
  metric project gets its gap and inset in millimeters, starting at 12.
- **Left out:** the WPF window the source kept for computers without WebView2. The web kit explains how to install it.
- **Verification:** `tests/test_renumber_numbering.py` and `tests/test_renumber_paths.py` for the rules, side by side with
  the source's; `tests/test_renumber_along_path_run.py` and `tests/test_renumber_along_path_page.py` on a stand-in for
  Revit; the whole of its Python but the window on pyRevit's IronPython on both .NET runtimes. **The port has not been run
  in Revit.**
- **Code review:** round one by GPT-6.3 Astra and Gemini 4 Neon, separately (29 findings, 22 different ones; 19 accepted, three
  in part or decided otherwise). Round two by Astra (11 findings, nine accepted, two in part).
- **Interface review:** both rounds by Claude Fable 5.2 (14 findings, then 11; one of them, on a way of loading the kit that no
  tool uses, not taken). The fixes from both second rounds have tests but no third review.
- **Shared kit:** the region that screen readers listen to is there from the start; the primary button fits a window at 200%.

## R16 - Spline to Arcs (2026-12-28)

- **Authorization:** Rob, 2026-12-27; scoped reuse remains ADR 0005.
- **Source checkout:** `design-technology`, commit `dacd80561f40b11108ed2da6290ccc349680f651`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R16). SHA-256:
  - `script.py`: `caad35d7d72f58679e0a2535159b9fd9759e86e0017f2c5dcd552b5b09669b50`
  - `family_lines.py`: `d9d8fc548f0b8646fdc84f8195e1b865e29d48480965ba7c37e0b1a7d24774fc`
  - `revit_errors.py`: `3a3dd4fefc4e958f973f3c1927eaeb1f16c33159fcc98ed207821df8da687275`
  - `fit_profile.py`: `9f8bd8ff9921e2b70e5a53b5495b6cf8d8a899872651f9d1dadaee90725058f8`
  - `sta_walls.py`: `a8e80dee8ae718d7779d199b1ecea2b17d6edd62b377f10be6652784f81a3606`
  - `dimension_plan.py`: `525bfbcb95dc1737c362c10567deb27e608f3be320cde8e9e1e76c195e0c350f`
  - `sta_settings.py`: `20ea8301a5104686ed288e0a7a2643b835006fdd65e5f7b86c0daa281ab3c3f0`
  - `spline_to_arcs_ui.html`: `6a9132b8758914fd9ab633166977b7cbe315bb31194fdbb7d048dc32ee24d5e5`
  - `sta-motion.js`: `8a46bbd7f9c94873d22f21d940e8082d5134a1aafc93b5ac7f09e374ec202f36`
  - `sta-motion.css`: `d6e11eda14bb3da90877dc5fbcb671a7936b8a71a8040380021dbd7403e62581`
- **Kept:** the fit (halving, Revit's own deviation at 17 points along each piece, softened joints, lines where the spline is
  straight), what a fit outside its limits suggests, walls by location line and side with every wall measured against its
  arc, dimensions on arcs or on a wall's face, families, and the remembered settings.
- **Changed, because it could lose work or make the wrong thing:**
  - Only the preview that is on screen can run, walls and dimensions included. The source took the wall settings again when
    the button was pressed.
  - The window says what goes with the spline in a project too. The source said so in families only.
  - Pinned and grouped splines are refused in projects too, where the source replaced them with loose lines.
  - A Revit error at commit takes the arcs back as well. The source did that only when there were walls, and otherwise left it
    to Revit's own dialog.
  - Nothing is converted if the project changed while the window was open. The source compared the spline alone.
  - The deviation is also measured at 256 or more places along the whole spline, and between any two of its knots. A sharp
    bend between a piece's 17 passed unseen in the source.
  - No arc is shorter than the shortest length. The source measured the spline there, which can be longer. A piece is halved
    by length where halving it by the spline's parameter would leave a half too short.
  - Walls are measured against their arcs once more after Revit has joined them, and taken back when one has moved.
  - A wall that the view cuts is dimensioned on its whole edge, or not at all.
  - A radius that stands for its neighbors too is marked TYP. The source only counted them.
  - Model arcs go on the spline's workset, where the source put them on the active one.
  - A spline in the main model while a design option is being edited, or in another option, is refused. The arcs would have
    gone to the wrong place.
  - When Revit would delete something along with the spline that the window didn't name, nothing is changed. The source
    deleted it, and said so in its log alone.
  - The new lines and walls are checked once more after Revit has saved them, and all of it is undone when one has moved.
  - Dimensions on arcs that Revit takes back again no longer take the arcs along.
- **Changed, because it stopped the tool:** symbolic lines are only given a setting that they don't have yet, because Revit refuses
  some of them; settings are kept when a wall type's name has letters outside ASCII.
- **Simpler:** the page draws the walls that Python planned; the source had a second copy of that math in the page.
- **Reworded:** one word for one thing. An arc or straight line of the fit is a piece; its limits are named as the controls are.
- **Left out:** nothing a user sees. The exterior side and "Delete the arcs" are no longer remembered: they belong to one spline.
- **Shared kit:** `changes.py` and `line_elements.py` in the web host, for any tool that changes the project or draws lines in
  the place of others.
- **Verification:** `tests/test_spline_arcs_profile.py`, `tests/test_spline_arcs_walls.py` and
  `tests/test_spline_arcs_preferences.py` for the rules, side by side with the source's; `tests/test_spline_to_arcs_run.py`,
  `tests/test_spline_to_arcs_drawing.py` and `tests/test_spline_to_arcs_page.py` on a stand-in for Revit; the whole of its
  Python but the window on pyRevit's IronPython on both .NET runtimes. The source passed its own checks in Revit 2022 to
  2027. **The port has not been run in Revit.**
- **Code review:** round one by GPT-6.3 Astra and Gemini 4 Neon, separately (22 findings, 16 different ones; 11 accepted, three
  in part). Round two by Astra (nine findings, eight accepted, one in part).
- **Interface review:** both rounds by Claude Fable 5.2 (21 findings, then six, all accepted). The fixes from both second rounds
  have tests but no third review.

## R17 - Segment Slicer (2026-12-28)

- **Authorization:** Rob, 2026-12-27; scoped reuse remains ADR 0005.
- **Source checkout:** `design-technology`, commit `dacd80561f40b11108ed2da6290ccc349680f651`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R17). SHA-256:
  - `script.py`: `e28a0df371f60e9842014d04320a2211db7e6f910852088c292bff842156e782`
  - `slice_selection.py`: `d0b5abd366028a7336e18d29d1fdaca531dcb7f464a051bfe00c44c6bac140cc`
  - `slice_window.py`: `b3c6d11de061c08fa5cc3f1768629deec98a211d37b70304593b8d64cc96c062`
  - `slice_geometry.py`: `e288dd43f244c2f8fcb45e7f0b305e4bfc341f0b9b9ce4b0430ad179452c01a2`
  - `slice_operations.py`: `a24fb7fee70a1a7a263d84c1ac6a147df40a964c5b2cc0218394add93bf1408a`
  - `slice_preview.py`: `d1364d80c0a7ff14aae907e21d576cb2023185422b367161ef278426967434b9`
  - `slice_ui.html`: `cf6a97dbc481cf4efbc1b4c0b248375ae49b086fec12de3a793a0efe809414e2`
  - `ss-motion.js`: `dee88f4aee0a8a8c088008c8970cd0a4f5516b3606c33fcbd24ad6c8f084a0ab`
  - `ss-motion.css`: `056a00e53336d0ee0dee3b52fe19db44a3a060a30bf96ee6ada27301482ac42a`
- **Kept:** both picks and starting from a selection, cutting at every crossing or not at all, keeping every segment or
  deleting inside or outside one closed boundary, adding the curves that touch the picked ones end to end, picking again
  from the window, the curve's view, plane, line style and family settings, and one Undo step.
- **Changed, because it deleted or kept the wrong thing:**
  - A point close to a corner of the boundary, or to the tip of a flat ellipse, could be put on the wrong side.
  - Two cuts are one only when they are one place along the curve. The source merged any two within 0.001 foot, so a
    curve that comes back to where it was lost a cut, and was kept or deleted whole.
  - A boundary that crosses itself close to a corner is found, and so is a curve that slips through a gap in one.
  - Model segments go on the curve's workset, where the source put them on the active one. Curves that design options keep
    out of reach are left alone.
  - The new lines are checked once more after Revit has saved them, and all of it is undone when one has changed.
  - A curve that would lie on itself in the picture, such as a circle on a wall seen from above, is left alone. The source
    sliced it unseen.
- **Changed, because it stopped the tool:**
  - Revit 2027 no longer has the call that the source uses to find where curves meet. Every curve stayed whole there.
  - A curve that something hangs on is left alone, and the window says so. The source undid the whole run.
  - A curve that a family parameter drives is sliced, and the parameter drives the new lines too. The source left it alone.
  - Ends that are too close together to tell apart stop only the chain that reaches them, not every chain in the view.
- **Simpler:** the window closes before anything is written, as in Formwork's other tools, so there is nothing to refresh.
- **Left out:** the sword-fighting characters of a Shift-click and their film quotes, and the button that traced the boundary.
- **Shared kit:** `changes.py` and `line_elements.py`, with Spline to Arcs.
- **Verification:** `tests/test_segment_slicer_geometry.py` for the rules, side by side with the source's on 20,000 cases for each
  function; `tests/test_segment_slicer_run.py` on a stand-in for Revit, once as Revit 2026 and 2027 and once as earlier ones;
  `tests/test_segment_slicer_page.py`; the whole of its Python but the window on pyRevit's IronPython on both .NET runtimes.
  **The port has not been run in Revit.**
- **Code review:** round one by GPT-6.3 Astra and Gemini 4 Neon, separately (22 findings, 17 different ones; 14 accepted, one in
  part). Round two by Astra (six findings, five accepted, one in part).
- **Interface review:** both rounds by Claude Fable 5.2 (ten findings, then four, all accepted). The fixes from both second rounds
  have tests but no third review.

## R18 - Grid Bubbles (2026-12-28)

- **Authorization:** Rob, 2026-12-27; scoped reuse remains ADR 0005.
- **Source checkout:** `design-technology`, commit `dacd80561f40b11108ed2da6290ccc349680f651`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R18). SHA-256:
  - `script.py`: `907bcc4c599540e36d3f1778ab6729a13eec154dedf10ae87031d167506088c7`
  - `grid_bubbles_core.py`: `b29734276af0b6c67a9628daa9fc92889390ae6c3b632325cfb26acb72c69052`
  - `grid_bubbles_ui.html`: `8e2b3124adc425a51dc8d833d7d89e63099939c2ce2fe4f8c48a30e90a1c8ea4`
  - `gb-motion.js`: `b153aff145d97cc1eaaea5a4e7a2d50bbeba73e2e07f54643ce82a52ef4126ff`
  - `gb-motion.css`: `9a546126b24b186d61ce6f1dcf9c73c2760ec8605caa37118a952cb1f3f10fb3`
- **Kept:** the views (the active one, its sheet's, or picked ones), bubbles by edge and by wing, exceptions for single grids,
  lines where most heads are or placed by hand, with the crop to judge by, a head going to 2D only together with its move, a
  transaction for each view, one Undo for a run, and the window staying open.
- **Changed, because it was wrong:**
  - Heads at both ends of a grid that move at once are judged by where both end up. The source held each against the place
    the other was leaving, so one of them needed a second run.
  - A run is also stopped when a bubble would change that the preview didn't show, when one that it showed would not, and
    when a head would go somewhere else in the project. The source compared only which heads move.
  - A head stays where it is when Revit doesn't say whether it is in 2D or 3D. The source took it for a 2D one, and could
    send a 3D head to 2D without saying so.
  - Grids drawn at exactly 15 degrees all belong to an edge. In the source each went either way, by how its ends were rounded.
  - A line placed by hand for a wing stays in its place when the wing's angle changes with the views.
  - One grid that someone else is editing no longer keeps the others in its view from changing.
  - When every view fails, there is nothing to undo. The source left an empty step.
- **Simpler:** Python joins the wings of several views, finds the places a line catches at, and keeps the plan that is on
  screen; the source's page did all three, and sent the plan back.
- **Different:** a curved grid is drawn curved, and wings are named by their grids.
- **Verification:** `tests/test_grid_bubbles_rules.py` for the rules, side by side with the source's on 20,000 cases for each
  function on three seeds; `tests/test_grid_bubbles_run.py` on a stand-in for Revit; `tests/test_grid_bubbles_page.py`; the
  whole of its Python but the window on pyRevit's IronPython on both .NET runtimes. The source passed its own checks in Revit
  2024, 2026 and 2027. **The port has not been run in Revit.**
- **Code review:** round one by GPT-6.3 Astra and Gemini 4 Neon, separately (21 findings, 16 different ones; 14 accepted, two
  declined). Round two by Neon, because Astra was at its usage limit (two small findings, both left as they are).
- **Interface review:** both rounds by Claude Fable 5.2 (13 findings, 11 accepted and two in part, then eight, all accepted). The
  fixes from the second round have tests but no third review.

## R19 - Bulk Crop Adjust (2026-12-28)

- **Authorization:** Rob, 2026-12-27; scoped reuse remains ADR 0005.
- **Source checkout:** `design-technology`, commit `dacd80561f40b11108ed2da6290ccc349680f651`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R19). SHA-256:
  - `script.py`: `e1eb08fd4f352577f481cf4abad740ceddc9427c92892eb9336aba5f8ecf71b9`
  - `crop_model.py`: `481488c70db91805bb996bcaae0ce1e606b33c92e3ef3cd28813511e03207d40`
  - `crop_adjust_ui.html`: `81e08bc9ed3b222b2b489128eeff9f94e69bc8a9d9a68b88f6095a218018d2f5`
- **Kept:** the three changes (expand, shrink, set size), distances on the sheet or in the model and read by Revit, linked or
  single sides, the annotation crop, coming off a scope box, outlines that aren't rectangles, the reasons for every view that
  stays, grids and levels behind the crop, the numbers in words, reading back what was written, the last settings, and the
  window staying open.
- **Changed, because it could do something else than it showed:**
  - Only the preview that is on screen can run, and nothing is written when a view's crop, annotation crop, scale, scope box, depth
    or place on a sheet has changed since, or when the sheet or a selected viewport shows another view. The source planned again
    when the button was pressed, and wrote whatever came out.
  - Every crop is read back after Revit has regenerated, and compared as a whole: its corners, the way the view looks, how far
    it sees, its scale, its scope box and its annotation crop. At the end of the run all of them are read once more, and one that has
    changed again takes the whole run back. The source looked at the size of a rectangle and the offsets that it had set, and at
    nothing after moving another outline.
  - In a view that is turned on its sheet, the sides, the width and the height are those on the sheet, and it is drawn that way. In
    the source they are those of the view in its own window, so that Top moves the right edge of a view turned clockwise.
  - An outline that Revit doesn't place in the frame of its crop stays as it is.
  - A view that would turn when it comes off its scope box stays on it.
  - Whether Revit can move an outline that isn't a rectangle is known before the run. The source found out during it.
  - An outline is only moved when every side of it moves by the distance that was asked for. The source went by its area alone.
  - A view that Revit takes back at commit doesn't take the others along: each has a transaction of its own, in one step to
    undo. The source had one transaction, and didn't look at how it ended.
  - A view that someone else is editing, or that is newer in the central model, is left alone, and says so.
  - Views, sheets, viewports and scope boxes are known by their unique ids while the window is open, because a sync can change the others.
- **Changed, because it was wrong:** a size or an offset that a view has already is no change. The source counted it as one. A distance
  that isn't zero is never shown as zero.
- **Simpler:** the annotation crop's distances are always on the sheet, as Revit keeps them. The source measured them in the model
  when the crop's were.
- **Different:** views are picked in the window, by name, sheet or selection, where the source picked viewports on the sheet, or
  views from a separate list, before its window opened.
- **Left out:** the example values for opening the page in a browser. The preview server runs the tool's Python.
- **Shared kit:** `words.py` and `remembered.py` in the web host. Grid Bubbles uses the first, too. `tool-ui.js` keeps a note of the
  browser about sizes, which comes as an error when a small window is maximized, from stopping a tool's page.
- **Also in Grid Bubbles:** a press right after coming back from Revit counts when a run would still do the same in every view;
  a page that breaks during a run says to look at the project; the report of the last run goes when the next one starts.
- **Verification:** the decisions side by side with the source's on 60,000 cases; `tests/test_crop_adjust_run.py` on a stand-in for
  Revit; `tests/test_crop_adjust_page.py`; the whole of its Python but the window on pyRevit's IronPython on both .NET runtimes.
  The source was used in Revit on elevations on a sheet; its own list of checks has no recorded results. **The port has not
  been run in Revit.**
- **Code review:** round one by Gemini 4 Neon and Claude Fable 5.2, separately (12 findings, nine different ones; eight accepted,
  one in part). Round two by Neon (two findings, both accepted). GPT-6.3 Astra was at its usage limit then, and reviewed the tool late,
  once that was back: 11 findings, nine accepted, one in part, and one that a later branch fixes in the kit. The fixes from that review have
  tests but no further review.
- **Interface review:** both rounds by Claude Fable 5.2 (12 findings, all accepted, then six and two suggestions, all accepted). The
  fixes from the second round have tests but no third review.

## R20 - Copy Scope Boxes (2026-12-28)

- **Authorization:** Rob, 2026-12-27; scoped reuse remains ADR 0005.
- **Source checkout:** `design-technology`, commit `dacd80561f40b11108ed2da6290ccc349680f651`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R20). SHA-256:
  - `script.py`: `b33308c58a2825a7cf4f566e0b6d91002dd726b213a16355a4e92ce2264db517`
  - `copy_scope_boxes_core.py`: `67032301397c0ca3ea1d2cacd74778d9e4652ed48046d725587a8b2bc09907e8`
  - `copy_scope_boxes_revit.py`: `56d4d58aac1ddca466642071ed056db561155ee109f89b08709cf3948197a6b1`
  - `CopyScopeBoxes_UI.html`: `3c15c57ac173d813138eccf7a268c952e7b5395e64077716661020e3f75749a7`
- **Kept:** the scope boxes of every loaded link in one list, a prefix and a suffix for all and a name of its own for each, names
  checked against the project and against each other before anything is copied, the same place, one Undo with the workset, and
  the window staying open.
- **Changed, for other firms:** the copies go to a workset that the user picks, or a new one by name. It starts with the one used
  last, when the project has it, or the one that most of the project's own scope boxes are on. The source always used one firm's workset, and made it
  when it was missing.
- **Changed, because it could do something else than it showed:**
  - Only the table that is on screen can run, and nothing is copied when the project or a link has changed since: a box that has
    moved, turned or has another name, a link that has moved or turned, another file, link, box or workset in the place of the one
    that was shown, a name that is taken meanwhile. The window reads its list again when it is old, and asks for another press.
  - Each copy is checked for its name, its workset and its corners, and taken back when one is wrong. The source reported a
    workset that it couldn't set as a note, and didn't look at the place.
  - All copies and the workset are looked at once more before the run is finished. When something else in Revit has changed one, the
    whole run is taken back, and the report names it. The source didn't look again.
  - No two links have the same name in the list.
- **Changed, because one could cost all:** each copy has a transaction of its own, in one step to undo. In the source, one scope
  box that Revit refused undid the others.
- **Verification:** `tests/test_copy_scope_boxes_run.py` on a stand-in for Revit; `tests/test_copy_scope_boxes_page.py`; the whole of
  its Python but the window on pyRevit's IronPython on both .NET runtimes. **The port has not been run in Revit.**
- **Code review:** round one by Claude Fable 5.2 and Gemini 4 Neon, separately (13 findings, 11 different ones; nine accepted, two in
  part). Round two by Neon (two findings, both accepted). GPT-6.3 Astra was at its usage limit then, and reviewed it late, once
  its limit was back (seven findings; six accepted, and the seventh is fixed in the web kit on a later branch). The fixes for those
  have tests but no further review.
- **Shared kit:** the bridge no longer takes a name such as "Tower 90Â°" for encoded text, in every web tool; `one_by_one` in
  `changes.py` can look at the whole before it is finished.
- **Interface review:** both rounds by Claude Fable 5.2 (12 findings, then nine, all accepted). The fixes from the second round have
  tests but no third review.

## R21 - Material Legend (2026-12-28)

- **Authorization:** Rob, 2026-12-27; scoped reuse remains ADR 0005.
- **Source checkout:** `design-technology`, commit `dacd80561f40b11108ed2da6290ccc349680f651`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R21). SHA-256:
  - `script.py`: `1897fd8cb87a369d967015e7e219dd723223b3fbf803a964f9c076df95d895f0`
  - `material_legend_core.py`: `8fbc39d54ea3d5589bd49d6edac0e6c4ff536736f9307557673cbec484faa7fd`
  - `material_legend_planner.py`: `663541f51d352b2e7c71d393b19fbc36f6deb47228420c748a3cd1680998b011`
  - `MaterialLegend_UI.html`: `55d44f2593c342925c47b28e2834240f598235eccb87df24bb7c703ce626131f`
  - `rg_fill_patterns.py`: `c019407f4cb6fa952a1fced336a45d4b64a059387aeb32089e9514bc3479c4d2`
  - `rgdt-fill-pattern.js`: `830d2cc91dff56e49172235285245fc0dc23abe58e2d78eb0f54419b5652f106`
- **Kept:** a legend in a new drafting view, in a new legend view (a copy of one that is there, emptied) or in a view that is there;
  the materials in use, in the view or on the sheet the tool was started from, or all of them; labels from the last legend, or
  from Mark, Description and name; their order; sizes as printed; border and hatch line weight; one filled-region type for each
  material; a second run that brings the legend up to date in place; and following a legend that was dragged.
- **Changed, for other firms:** sizes are in millimeters in a metric project. The types start with `Legend_`, which each legend can
  change. A type that somebody else made is never taken over because of its name; the source did that for its older version's.
- **Changed, because it could do something else than it showed:**
  - Only the preview that is on screen can run, and nothing is written when the project has changed since in a way that matters.
    The source planned again when the button was pressed, and wrote whatever came out.
  - A material that looks different now is a change. The source said "Unchanged" and "Up to date", and changed its type all the same.
  - Every swatch, label and type is read back before the change is kept, and once more after Revit has committed it. The source
    looked at nothing after writing it.
  - The preview says which filled regions outside the legend change along with a type, copies of a swatch among them, and which
    dimensions go with a swatch that is drawn again or removed. The source said neither.
  - A swatch that is kept without being chosen is shown as it is in Revit. The source showed its material's new look.
  - A new view that a view template gives another scale is drawn only after the preview has been made again for that scale: model
    patterns come out larger or smaller. The source drew it at the scale that it got.
- **Changed, because it could lose or miss something:**
  - A label that was edited in Revit is kept. The source wrote the old one over it when anything else about its row changed.
  - Another space between rows or before the labels moves what is there. The source drew every swatch again, and Revit deleted
    the dimensions on them.
  - The Description of a type is left to people. The source wrote the label there, also for a row that it called unchanged.
  - Swatches and labels are found by the marks on them, and materials by their UniqueId. The source went by element ids, which can
    change when a workshared project is synchronized: it would have drawn the legend a second time over the first, or put
    another material in a row.
  - Swatches that were dragged without their labels go back. The source followed them, and left every label beside another swatch.
  - Only what has the tool's own mark is changed or deleted. The source trusted the ids in its record.
  - A swatch that was given another type gets its own back.
  - A legend in a group, a pinned one, or one that someone else is editing or has changed in the central model, says so before
    the run. A dimension that goes with its swatch is in the report.
  - A row that is kept without being chosen, and can't be drawn any more, says that it goes. The source dropped it without a word.
  - A sheet that is called Finish Legend no longer takes that name from a new view.
- **Simpler:** one transaction for everything. The source had three, in a group.
- **Verification:** `tests/test_material_legend_rules.py` for the rules, side by side with the source's; `tests/test_material_legend_run.py`
  on a stand-in for Revit; `tests/test_material_legend_page.py`; the whole of its Python but the window on pyRevit's IronPython on
  both .NET runtimes. The source's guide has no recorded run of this version in Revit. **The port has not been run in Revit.**
- **Code review:** round one by Gemini 4 Neon and Claude Fable 5.2, separately (22 findings, 18 different ones; all accepted, two in
  part). Round two by Neon (six findings, five accepted; the sixth was about records that no version has written). GPT-6.3 Astra was
  at its usage limit then, and reviewed it later (12 findings, all accepted, one in part). Those fixes have tests but no further
  review.
- **Interface review:** both rounds by Claude Fable 5.2 (11 findings, then six, all accepted, two of them in a lighter form). The
  fixes from the second round have tests but no third review.

## R22 - Type Mark Sync (2026-12-28)

- **Authorization:** Rob, 2026-12-28; scoped reuse remains ADR 0005.
- **Source checkout:** `design-technology`, commit `dacd80561f40b11108ed2da6290ccc349680f651`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R22). SHA-256:
  - `script.py`: `611e12c4965509e01b049e49c1eb70cdb4b4092bdf9fa3abb21039294d99fb07`
  - `finish_mark_core.py`: `f740793c15008d7669f0df9581e081038a8d640155630b25511be60145085483`
  - `finish_mark_revit.py`: `7c517cee2e530625d34c0e8ad60519789d08557d135c98316d733dcad5d1ad44`
  - `finish_mark_export.py`: `cd562813467c3912c6cd21aff4c7fe738145a1d00137891c4edc5bc2de1e9ff5`
  - `finish_mark_sync_ui.html`: `acb72be0601512418dd391ca998ec946469d3df8403bad0515b43d0f842b469a`
- **Kept:** which layer, panel or parameter governs a type, and when a person has to decide; a mark that the user types; the code in
  a type's name changing along, on request; types that share a mark; the project, the view or the selection; the section of the
  layers; Select in Revit; the Excel file; types borrowed before the run, and the one that somebody else has left as it is; marks
  and names in one transaction, each read back; no promise of Undo after borrowing; an Excel file that is replaced only once the new one is whole. Walls are left out, as in the source.
- **Simpler:** Python works out every mark, name and reason, and the page shows it. In the source, the page had the rules a second time,
  and sent what it had worked out along with where each name came from, for Python to check.
- **Changed, because it could write the wrong mark or name:**
  - Only the list that is on screen can run, and nothing is written when a type, a mark, a material or a name has changed since. The
    source skipped such types and wrote the others.
  - When the layer that shows has a material without a mark, the user decides. The source took the mark of the next finish layer: an
    underlayment's for the oak on top of it. The same goes for a glazed roof in which some of the panels have a material without a
    mark, or are walls, and for a Generic Model with one mark on the type and another on its elements.
  - The materials of a panel in the roof count beside those of its type. Shared families in a Generic Model make it a decision when they
    have a mark of their own. A layer whose material is gone is not taken for `<By Category>`.
  - When every panel of the roof type's own was replaced, or Revit doesn't say what a panel is made of, the user decides. The source
    could give the roof the mark of glass that isn't there.
  - A layer that the user picked and that has another material since, or no mark, has to be picked again. The source went back to
    the one that it would have chosen itself.
  - A dimension or a rating in a name is no code. The source could turn `3" Slab` into `CN-01" Slab`, and `UL-D916` or `R-30` into `CN-01`.
- **Changed, because it could write an old mark:** in a workshared project, a type stays as it is until the user has reloaded the
  latest when its material has a newer version in the central model, or anything else that a mark chosen by the tool goes by: the
  other panels, and the elements and nested families of a Generic Model.
- **Changed, because it asked again:** a type that has one of the marks that a decision is between counts as decided. In the
  source, a roof with two faces that show needed a decision every time the tool was opened.
- **Changed, because it could take long:** Generic Models are only read when the user asks for them or has selected one, because
  every element's own parameters have to be looked at. When someone is synchronizing, the tool waits 20 seconds for the central
  model, and then says so. Revit by itself waits without an end.
- **Changed, for other firms:** the Excel file has no colors, and layers are measured in the project's units.
- **Verification:** `tests/test_type_mark_sync_rules.py` for the rules and the Excel file, side by side with the source's on 60,000
  records before the changes above; `tests/test_type_mark_sync_run.py` on a stand-in for Revit; `tests/test_type_mark_sync_page.py`; the
  whole of its Python but the window, with pyRevit's own xlsxwriter, on pyRevit's IronPython on both .NET runtimes. The source has
  been run in Revit 2024, 2026 and 2027, but not in a workshared project. **The port has not been run in Revit.**
- **Code review:** round one by Gemini 4 Neon (16 findings) and GPT-6.3 Astra (15), one after the other, all accepted, some in part.
  Round two by Astra (11 findings, all accepted). Rob asked for a third round, by Astra as well: six of the 11 were solved and
  five in part, and there were ten findings, all accepted. The fixes from the third round have tests but no further review.
- **Interface review:** both rounds by Claude Fable 5.2 (14 findings, then eight, all accepted). The same goes for the fixes from its
  second round.

## R23 - Materials Batch (2026-12-28)

- **Authorization:** Rob, 2026-12-28; scoped reuse remains ADR 0005.
- **Source checkout:** `design-technology`, commit `59d4294a00abc9bcef94b193bee0c85322c6af7f`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R23). SHA-256:
  - `script.py`: `c7776c139a90f613fc189450eb3092d02448beed0b28a956d289ef36abadf6b3`
  - `controller.py`: `f5ac70904fb237f987b35e37ef1605b11f4a1a9f866f7724ba132f6e181b9d6b`
  - `recent_libraries.py`: `14648ed47419844a5874aed1f1293c64677adc01cd24ec7feac56d6a0bc28584`
  - `apply_run.py`: `199e446711736f19d5f3d8cd4312f1b7f5f93840740a429cd4d49e96f81226be`
  - `material_source.py`: `6838890ed906c4a707a275ced4976a28144fa1ce2067eaf3ebc629ee66407305`
  - `graphics_resolver.py`: `00950dd34dea51184448d102fb26419817b691790292013e58260dec5d19f3bc`
  - `reconcile.py`: `3a9f674183c0cb0fa47542e9740d395e4c8793bf855bdcf54fa9d8262a1c737b`
  - `library_workbook.py`: `9f74ee89ff9bf4c51ead5bd7c9f7cd2faace91d47996f5ffb47eca19c2244c83`
  - `revit_materials.py`: `7dfe5ec0b88c15f371adbb63161333c43cd454e25f6c6fbf3597fa3d94769bdf`
  - `RG_TYP_PATTERN_MAPPING.xlsm`: `d4a790cf8f7c7196bdaf19533c84d28145775ae78c6d36693ae84bb47c75d4d0`
  - `materials_batch.html`: `491f48738ea19e206baeff9629623926d2d619a451a40c6bba44bb006b114310`
  - `materials_batch_swatch.js`: `6213545ec15e124c9227d45594ea867d179fb8477b385f3223146f80a53c658f`
- **Kept, but for the words:** every rule for which material a row is (by Mark; by name for a row without one; a Mark cleared in
  Revit; two materials with one Mark; retired ones; earlier namings), what counts as different, leftovers and their scope, names,
  the three choices for graphics, edits that wait until their material has them, the import, the hidden sheets and the format of the
  library, and all that keeps the hidden Excel in check. A library works in both tools.
- **Kept, and written anew:** the order of a run (new version of the library, Revit, swap), what the window has loaded, and the Revit side.
- **Changed, because it could throw graphics away:** a run blanked the graphics that a library had for a finish code without a
  standard, also in Custom. They stay now, in the library and in the project. When there is a standard for a code, it still replaces
  custom graphics, after asking.
- **Changed, because it could lose something in a library:**
  - A run reserves the library, so that two people's runs can't mix their files, and writes from a copy of what was read. The source opened the
    library itself a second time to take out what Revit had skipped, and could write into other rows when somebody had sorted it meanwhile.
  - What somebody saves in the last moment, between two attempts to replace the file, stays the library. The source replaced it. A
    backup is only deleted once it is sure that it is the version that was read.
  - Every new version is read back before Revit changes anything, because a Mark can be a formula that goes by what was written.
  - An import is complete before it goes to its place, and one over a name that has working files of an earlier run beside it, or that
    somebody has just used, is refused. No working file is written over or deleted that isn't of this run.
  - A list with a column of its own called Graphics or Transparency, or a sheet called `_MaterialsBatch`, is the user's. A formula that
    shows nothing still takes its column, and a Mark or a Name that is a formula can't be edited here.
  - When two columns could be the Mark or the Name, the same one is read and written. The source could read one and write the other.
- **Changed, because it could delete or rename the wrong material:** a material that a row of the library belongs to is never offered as a
  leftover, also when it has a placeholder's name or when the row's Mark is edited. Which material a row is, is found before anything is
  edited, and no material can be two rows'. A choice to retire or delete is for one material, by its unique id, and only as it was.
- **Changed, because library and project could lose each other:** what Revit doesn't take isn't written into the library at all. The source held
  back only some Marks and Names, so that a row could end up without both, or with the standard of a Mark it never got, and wrote them
  after all when Excel failed twice. Reload takes over names that somebody changed in the library. The report says what an Undo needs.
- **Changed, because it could change more than the window showed:** only what is different is written. The source swapped a drafting pattern
  for a model pattern of the same name.
- **Changed, because it could do something else than the window showed:** the project is read again when the button is pressed, and nothing
  is written when a material that the run touches has changed since. The source went by the project as it was when the
  library was opened.
- **Changed, because it could say something that isn't so:** every material is read back before it is kept and once more after the commit, and
  what another add-in has changed by then is reported. A new library has the tool's columns from the start.
- **Changed, because it took seconds:** with 600 rows and 2,000 materials, every edit compared each row with every material.
- **Changed for Undo:** a run is one step, the leftovers included. The source left up to three. Undo doesn't reach the library, and the
  window says so.
- **Changed for workshared projects:** when someone is synchronizing, the tool waits 20 seconds for the central model, and then
  says so. Revit by itself waits without an end.
- **Changed, for other firms:** Rockwell's standard (`RG_TYP_PATTERN_MAPPING.xlsm`) is not included. A firm fills `standards.csv` by an
  override; without it, that choice is unavailable, and a library opens in Custom, in which empty cells leave the project alone. The
  finish codes of a firm's standards and of its library count beside the usual ones. "RG Standard" in a library is written
  "Standard", and still read. The folder `Scripts and Plugins/Materials` is no longer looked for.
- **Changed in the window:** graphics that were edited, or given to the standard, can be taken back. An open row says what happens to its
  material, also when it is made, renamed or deleted. The report says what one Undo takes back. A pattern that is there as a model and as a
  drafting one says which it is.
- **Changed after a third review (2026-12-29), because a wrong material could be changed, made twice or deleted:** an edited row stays the material that it
  was when it was edited, also when the project is read again. When the library or the project says something else by then, the rows are blocked with
  the reason. A project that is behind the central model makes no new material. A second column with one of the tool's headers, or a name or a hidden
  sheet that isn't the tool's, stops the tool from writing. What Excel gives back is compared whole, an import has to have the materials that the
  user saw, and no advice says to replace one version of a library by another.
- **Left out:** libraries as CSV with a JSON file beside them, which the source itself only read for old projects.
- **Reviews:** the code by GPT-6.3 Astra (23 findings, then 16) and Gemini 4 Neon (19); the interface by Claude Fable 5.2 (21, then 6). All but
  a small part of one were accepted. The fixes after each second round are tested, and no other model has seen them.
- **Verification:** `tests/test_materials_batch_rules.py`, side by side with the source's on 30,000 libraries (121,265 rows) before the
  changes above; `tests/test_materials_batch_library.py`; `tests/test_materials_batch_run.py` on a stand-in for Revit and one for
  Excel; `tests/test_materials_batch_page.py`; the whole of its Python but the window on pyRevit's IronPython on both .NET runtimes, with
  the real, hidden Excel. The source has been run in Revit 2024 and 2026. **The port has not been run in Revit.**

## R24 - Auto Tag (2026-12-28)

- **Authorization:** Rob, 2026-12-28; scoped reuse remains ADR 0005.
- **Source checkout:** `design-technology`, commit `59d4294a00abc9bcef94b193bee0c85322c6af7f`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R24). SHA-256:
  - `script.py`: `279c6dd3397c45937bbcb483ce5b5e37b7cd75d7ad4d88ad18ff528e3a9db65a`
  - `autotag_ui.py`: `d910835a6499e3d90e75fea578423ffcfe49bd2f10e71d0e08dc42219ca79c84`
  - `autotag_state.py`: `481e58d0a10ec27df3d35b1c65d7280ed81c69f7c80a401636792235c35d28eb`
  - `autotag_scope.py`: `d19057bfcd21f729766a9038e4da8f73a0a946379f387b5324a1207ff8975323`
  - `autotag_discovery.py`: `016aa9601e635892fcbf86a2b8e18e4de1f7d7ec1ee65c3601a92232d263f81e`
  - `autotag_index.py`: `90f4b39192452ce74a36ff6eae394d4199694fe4007140145b6ca2ea87871e35`
  - `autotag_categories.py`: `36befd5e77575539dda3a78e6bb1b0bb1a6ac9d850da7f1cb4803afeb9ebd385`
  - `autotag_planner.py`: `f1fc4f825a1aec5595207675f190b5deb9a8aa2f5c4f6e3ed63c15d6d4c7b090`
  - `autotag_presets.py`: `1d8e9697e9e1535344e98976f1027edeb2ebebf535b930ee80ce9b4071302935`
  - `autotag_linework.py`: `8df297227d0ff52fbe9aa013e26a93d566b6066516c96ade36db56412a0c8a3b`
  - `autotag_commit.py`: `fb4b1ac93d98e6a2cd372567832f6763f569073908d402b08fe932f148ea7d57`
  - `index.html`: `7c581672eb07d1cd7268ed4e276e68053abfde5bea3b793872eb889696091235`
  - `auto-tag.css`: `38ab3af0da0d6f2e95b81db2c64cab9350afa6560b6140e59c894f37ba6a7d48`
  - `at-app.js`: `271700ccb832a9626a6a8390624ae5c83f41471a4756c4c53176ec1f30617da7`
  - `at-preview.js`: `f50a600b0f4429c7cbc406fcd14a8f9be890f20cf1e69163334cf136f545fa89`
  - `at-glyphs.js`: `52fc42fa0499b5350f9a343c630b8ce1e9642e452db3d1b59b721e48cc379876`
- **Kept, but for the words:** which tag category goes on which category, the nine positions, the offset on paper, a tag that is level with the
  middle of its element, the room's own point for a room whose middle is outside, what counts as tagged (any tag of the category and
  multi-category ones, shared by a view and its dependent views), the crop, linked models by how a view shows them, one transaction for each
  view, taking back a run, overlaps that are only reported, presets, and the preview from the family's own lines, annotations in it included.
- **Written anew:** which views are on a sheet, because the source had that from Tag Doctor, a tool of somebody else's; and the
  window, which works in steps of its own instead of external events.
- **Changed, because tags could land in the wrong place:**
  - A tag with a leader. Autodesk's documentation says that the point it is made at is the end of the leader, and not the head. The source
    took it for the head, and then moved the head by a distance. Here a tag is made without a leader, measured by its real box, and its head is
    put in its place after the leader is on. The source measured such tags by their family's sample text.
  - A project that changes while the window is open. Every view, and which elements have a tag, is read again right before the view is tagged. The
    source went by what it had found before, so that a tag could go to where something was, or beside a tag that somebody had made meanwhile.
  - An area with a hole. Its middle can be in the hole, which the source took for a part of it.
  - A plan that is turned. Revit's boxes run along the axes of the model, so in such a plan they are larger than what is in them. The source
    went by them for the elements. Here an element's own geometry says where it ends, and the box of a tag is worked out from its family
    and from Revit's box. When either can't be told, the tag goes further away, and the report says so.
  - An element that the crop cuts off. Its tag goes beside what is left of it, where the source took the middle or the side of all of it, which can be
    far outside of the view.
  - What only shows as the underlay of a view. It gets no tag, and is counted. Rooms that aren't enclosed get none, either.
- **Changed, because it left things behind:** a tag that can't be put in its place is deleted again and counted, where the source left it on its element.
  No tags are made in views that don't show them, or where the annotation crop would hide them. A tag of a room, space or area that goes outside of it always gets a leader: without one,
  each is a warning in the project that stays.
- **Changed, because it could do something else than the user chose:** a rule whose tag type isn't in the project waits until another is
  chosen. The source took the category's default type. When there are other views on the sheets than those that were looked at, or a tag type is
  gone, nothing is made until the user has looked again.
- **Changed for the count:** elements that a view and its dependent views share are counted once, where the source said "up to".
- **Changed, because it was easy to lose:** a run that goes on after Stop, or that tries once more what got no tag, is one run with the part before it,
  for the report and for taking back. Both stay when elements are found again.
  The report can select what got no tag and the tags that lie on others.
- **Changed, for other firms:** views can be sorted out by Revit's view type and by every text parameter that the project gives its views, where the
  source knew `RG View Category`. Metric projects start with 3 mm.
- **Changed after a third review (2026-12-29):** Take back is only for the tags of the last run that made some. After an Undo in Revit the counts and the report go
  by the tags that are there. A room gets its tag where the crop shows it, whatever the crop's shape is, and none when it shows nothing of the room. In a turned
  plan a tag is never taken for smaller than it can be, so one above or below its element can be further away than the offset, and the report says so. An
  element that got no tag in one view gets it in another view that shares its tags. A view whose crop has a part that was moved is named in the report.
- **Left out:** the launch log.
- **Verification:** placement (40,000 cases), crops (20,000) and overlaps (3,000 views) side by side with the source's, without a difference;
  `tests/test_auto_tag_rules.py`; `tests/test_auto_tag_run.py` on a stand-in for Revit; `tests/test_auto_tag_page.py`; the whole of its Python but the
  window on pyRevit's IronPython on both .NET runtimes. The source's parts were measured in Revit 2022, before its last changes. **The port has
  not been run in Revit.**

## R25 - Legend Labels (2026-12-29)

- **Authorization:** Rob, 2026-12-29, for the six tools that credit Junho Lee; the license is [ADR 0011](../decisions/0011-tools-under-gpl.md)'s.
  GPL-3.0-only, from pyChilizer's Tag Legend by Daria Ivanciucova, which Junho Lee brought into the source toolbar. None of the first version's
  code is in the source as it is today. Both are named in the tooltip and in the guide.
- **Source checkout:** `design-technology`, commit `59d4294a00abc9bcef94b193bee0c85322c6af7f`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R25). SHA-256:
  - `script.py`: `126cd11e61ec6dd9826ddcb3b747b3a1b6fa1910d2ae2f7e08b99ffbf219f431`
  - `tag_legend_core.py`: `a9b9af937692f8d5888eac5e00778ce132435b8c45b712b33a0d1a87e07ca0a8`
  - `tag_legend_ui.html`: `42455d72afab8c02d24f67b5beb5c993fcdbe55480d537cb813749dc630b8ade`
  - `tl-motion.js`: `85bd94123681acff9356ed9b88308f933109bc015107cdbe59f566caf57718a9`
  - `tl-motion.css`: `15f3c36c1f419cea52c892b458835303480abc6ef24308e1c18520230864d221`
- **Kept, but for the words:** which parameters are offered and for how many components they have a value, a dash for an empty one, no line for
  one that the type doesn't have, no label without any value, the order of the lines, the name before a value, one text style or one for
  each line, the six places, the distance of 0.02 feet on the sheet, stacking by the height that Revit measures, and removing labels that nobody needs.
- **Written anew:** all of the Revit side, the plan and the window.
- **Changed, because a second run did the wrong thing:**
  - The source compared a label by its text alone. Another place, another text style or a component that had moved made no difference
    to a label whose text was the same. Here text, style, place and alignment count.
  - A label that changes stays the same text note, with its leaders. The source deleted it and made another one, and when that failed the label was gone.
  - Going from one note to a note for each line, or back, always takes the first ones away. The source left them under the new ones when old notes weren't
    to be removed.
  - A label that somebody moved keeps its place beside the component until another position is chosen, and a pinned one stays.
  - A text style whose size has changed moves the lines under it. The source took such a label for unchanged.
- **Changed, because it deleted what it shouldn't:** a copy of a label that somebody made and edited is their own text now. The source took it for a duplicate of its
  own. In a duplicated legend, and beside a copied component, a copy is taken over instead of being written again, also after the component was swapped for another
  type. When a type or one of its parameters can't be read, or a component is only hidden, its label stays. An old label goes with all of its notes or not at all.
- **Changed, because it could say something wrong:** of two parameters with the same name the source took the last. Here one without a value doesn't count, and two that
  disagree are left alone with a sentence. A label that came along with a copied component goes when that component has no such value: it could be a
  wrong fire rating.
- **Changed for the lines:** a value with two lines is one line of the label with one text style. The source counted it as two, so that the styles below went to the
  wrong lines. Each note is the line of its parameter, whatever the order is, and not the line with a number.
- **Changed for the place:** a label above a component is aligned to its top, too, and its bottom is measured. The source aligned it to its bottom, and Autodesk's
  documentation doesn't say what the place of such a note means.
- **Changed in the text:** "Type Mark: D1", without a space before the colon.
- **Changed for workshared projects:** a component is known by its unique id, because the number of a new one can change when it is synchronized. A label that
  somebody else is editing, or that is newer in the central model, is left alone, and the window says so.
- **Added:** the window starts with the settings of the last run in that legend, which it reads from the labels, so that an update is one press.
- **Added:** the window tells what somebody wrote in a label in Revit apart from what the tool wrote, before it is replaced, and the report has those words.
- **Verification:** `tests/test_legend_labels_rules.py`; `tests/test_legend_labels_run.py` on a stand-in for Revit; `tests/test_legend_labels_random.py`, 250 random legends
  that are edited and run fifteen times each (12,000 were tried once, without a wrong label); `tests/test_legend_labels_page.py`; the whole
  of its Python but the window on pyRevit's IronPython on both .NET runtimes. **The port has not been run in Revit.**

## R26 - 3D by Workset and 3D by Scope Box (2026-12-29)

- **Authorization:** Rob, 2026-12-29, for the six tools that credit Junho Lee; the license is [ADR 0011](../decisions/0011-tools-under-gpl.md)'s.
  GPL-3.0-only: 3D by Workset is adapted from EF-Tools by Erik Frits, and 3D by Scope Box, by Junho Lee, has shared its code since 2026-09. Both are
  named in the tooltips and in the guides.
- **Source checkout:** `design-technology`, commit `59d4294a00abc9bcef94b193bee0c85322c6af7f`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R26). SHA-256:
  - `core.py`: `443cb35e5dc7004297024b4b5fb50fec54e0587ea1916b0648d2bedb06dd336f`
  - `host.py`: `9834c70c9e05d450de1b7864df55d7885066d339c1a3025cf80de5a40c1cd915`
  - `dialog.py`: `5fc2c620ce71c351e46fa6d6f6b69d3bf24d912efbe60b8d068e45594bd2988d`
  - `CreateViewsWindow.xaml`: `a7bb589c3b826fc2d2061d52978dc98c8e66cef4f8bb2fca86de38e2b3e623fc`
  - `fromWorkset.pushbutton/script.py`: `be44e12b8efe97256d51dbcc802ed3d941f0e1380530b720b626519c9c5776cd`
  - `fromScopeBox.pushbutton/script.py`: `ff3875ade7e0df6a82feaf9c30777f06b6e4fb053457c115b6734e6425228560`
- **Kept, but for the words:** nothing is checked at first, search and filters, the name that is put before each and the view name in the list, no change to a view
  that is there, a transaction for each view, the view template taken off the new view only, one visible workset, a section box from the edges of the scope box, Stop
  between two views, and where each view is in the Project Browser, read after it was made.
- **Changed for other firms:**
  - The 3D view type is chosen in the window. The source takes the one with "3D View Coordination" in its name, and doesn't open when there is none or two.
  - So is the folder in the Project Browser. The source sets RG View Category and RG View SubCategory to 03-Coordination, and can't make a view in a project
    without these two parameters. Here the texts that sort the Project Browser are read, and a new view gets the values that the views of the chosen folder have.
    It can also be left to Revit.
  - Both are remembered for the next time.
- **Changed in what counts as there:** only a 3D view. The source also counts a plan, a sheet or a view template with the same name.
- **Changed in the list:** one that has its view already can't be checked, and the list says where that view is. The source lets it be checked and then skips it.
- **Changed in the section box:** it has the ways of the model when the scope box isn't turned, and is turned as little as possible otherwise. The place is the same.
- **Changed in the run:** the window stays open. When something changed since the list was shown, nothing is made; the source stops at the first view that this
  goes for. A view is looked at before Revit commits it: its name, its folder, no view template, the visibility of every workset, or whether the section box is
  where the scope box is. As in the source, the workset or the scope box is looked at again just before its view is made.
- **Changed in what is read:** views of assemblies are left out, because their names and folders are their own. In Revit 2026 and later a folder can come from a parameter of a view's
  sheet or level; those aren't taken for texts of the view.
- **Verification:** `tests/test_views_3d_rules.py`; `tests/test_views_3d_run.py` on a stand-in for Revit; `tests/test_views_3d_page.py`; the whole of its Python but the
  window on pyRevit's IronPython on both .NET runtimes. **The port has not been run in Revit.**

## R27 - BIM Help (2026-12-29)

- **Authorization:** Rob, 2026-12-29, for the six tools that credit Junho Lee. MIT: it is built on nobody else's work. Junho Lee is named in the tooltip and in the guide.
- **Source checkout:** `design-technology`, commit `59d4294a00abc9bcef94b193bee0c85322c6af7f`; `script.py` SHA-256
  `c717c57b9a2b51cf343a4857a09bbef823b76541715227eedf600b8cdc31d3db`. Where it went is in [source-parity.json](source-parity.json) (entry R27).
- **Kept, but for the words:** the choice in a small dialog, a mail with the names of the project and the view, percent-encoded, the form for suggestions, and that it works
  without a project.
- **Changed for other firms:** the address and the form are the firm's, `identity.links.help_email` and `identity.links.suggestions`, both optional. The firm's support page,
  which every firm has, is a third choice. With only one there is no dialog.
- **Changed in the run:** when Windows can't open the mail or the page, the tool says so, with the address. The source did nothing then.
- **Not taken:** the source's stock dialog for when its shared dialog is missing. Here both come from the same generator.
- **Verification:** `tests/test_bim_help.py`, and on pyRevit's IronPython on both .NET runtimes. **The port has not been run in Revit.**

## R28 - Replace Element (2026-12-29)

- **Authorization:** Rob, 2026-12-29, for the six tools that credit Junho Lee. MIT: it is built on nobody else's work. Junho Lee is named in the tooltip and in the guide.
- **Source checkout:** `design-technology`, commit `59d4294a00abc9bcef94b193bee0c85322c6af7f`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R28). SHA-256:
  - `script.py`: `f960c662abf2cb98e8d465362a11813f4f15b305e4eed9d185d04e4b69c89f95`
  - `replace_element_ui.html`: `1a4bacd48ba307d8a1841cefb7ec84d814ca035dfcc7243934e67686499d5d41`
  - `rules.py`: `fde863ec6e263835b3f24fa3b5ca2543b1c9ae3a833ff30eb515cb0ff84a2842`
- **Kept, but for the words:** any model category for any other, picking or what is selected, nothing before a preview, the Type Mark before and after, values by parameter with a
  reason for each that is lost, another tag type for a tag that can't come along, what else goes, pinned elements only when the user says so, a look at the new type by making
  one and taking it back, and the new elements selected in the end.
- **Written anew:** all of it.
- **Changed, because it lost what it needn't:**
  - Where Revit can change the type of the element, it does. The source deleted it there, too, with its dimensions.
  - A tag moves to the new element (`IndependentTag.AddReferences`, since 2022) and stays itself. The source made another one, and lost those that were on several elements. When
    Revit refuses that, another one is made as in the source. Material tags and keynotes are lost, with the reason: the source made others, which would have shown something else.
- **Changed, because the new element could be wrong without a word:**
  - Its place is measured and put right, by its offset, because what stands on a level can't be moved up or down. Where Revit counts the height from depends on the family, and the
    source didn't look at what came of it.
  - A mirrored or flipped element is mirrored again. The source knew nothing of that, nor of what hangs upside down.
  - An element in another design option than the active one, in a group or an assembly, or in another family is left out with the reason. The source put the new one into
    the active option.
  - Revit's own parameters are found by their number and shared ones by their GUID, and a name that is there twice counts for nothing. The source took the first of that name. A
    length is not given to an angle of the same name.
  - Before the old element is deleted, that is tried and taken back, to see what else would go. What the window didn't list stops it. The source relied on what Revit calls the
    dependents of an element.
  - Shared families in the old one, dimensions that only lose a segment, and connected pipes, ducts and circuits are listed.
- **Changed in the run:** each element has a transaction of its own in one step to undo, so that one that Revit refuses costs the others nothing. The source did all or nothing.
  A pinned element is left out and doesn't stop the others, and the new one is pinned again.
- **Changed in the list:** elements of one type that go the same way are one entry. The source had a row for each. It also works in a view that can't have tags.
- **Verification:** `tests/test_replace_element_rules.py`; `tests/test_replace_element_run.py` on a stand-in for Revit; `tests/test_replace_element_page.py`; its Python but the
  window on pyRevit's IronPython on both .NET runtimes. **The port has not been run in Revit.**

## R29 - Tag Doctor (2026-12-29)

- **Authorization:** Rob, 2026-12-29, for the six tools that credit Junho Lee. MIT: no third-party code in it. It grew out of Refresh Tags by Junho Lee, who is named in the tooltip and in the guide, with
  Rockwell Group Design Technology, whose tool this is.
- **Source checkout:** `design-technology`, commit `59d4294a00abc9bcef94b193bee0c85322c6af7f`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R29). SHA-256:
  - `script.py`: `d6673ee1de0b44920c3724b154fceab058e561fe362380d6bda6773ca98f9f8b`
  - `tag_diagnosis.py`: `ad7527ade7a46cc69bec6b124f054f49b108f9f82dc5b49652ccf18d7d324168`
  - `tag_notes.py`: `fbfb283293da9768d5db50bf46faf2c22854f0ebe501d7c548ffaca850d05cc5`
  - `tag_reconnect.py`: `6e164ba364b9b61d1aa71ed3ece92078d4b2bca1df341a192688c35b2fe6e434`
  - `tag_refresh.py`: `e33e35289232a3cdd759612794b27236835d8e4dc5b5343fe0cb1426c20694fc`
  - `tag_doctor_ui.html`: `caa5e5858d520c6c1548f1460bc44042c7519590357f14486d4d99fc25629559`
- **Kept:** scan, read the sentence, fix; tags together by cause, with one sentence and one fix; what a material tag prints is only believed once Revit has drawn its view, and is read by opening the sheets
  one after the other; Go to, Select, the refresh by moving a tag out and back; only tags that lost what they were on can be deleted.
- **Kept, because it was measured in Revit there** (2024 and 2025) and is in no documentation: that material tags have no text, or an old one, before their view is drawn; the two waits; that a tag that lost
  something in a link gives no reference; where a text note lies about its insertion point; that `ShowElements` asks in a box of its own.
- **Whose model a link is (2026-12-30, on Rob's word):** the source goes by Rockwell's own names (`RG-` worksets, `Z-Link`, `RWG`), which mean nothing elsewhere. Here each link is compared with the open
  project: Organization Name, how the worksets are named, and a job number, as far as these set some links apart. Where there is nothing to go by, or the signs contradict each other, the tool asks; the source says "Others". Answers stay on the user's
  computer; the source shares them through a store on Rockwell's network. A material tag on another firm's model is worth a look (Rob) and doesn't count as printing wrong; the source counts it.
- **Not taken:** the rest that follows from it in the source: a line for every tag that reads a linked model, and the check for walls in one plane. Annotations that stand in for tags and the check of finish codes: they rest on Rockwell's prefixes. The Excel file, and the evidence mode.
- **Written anew:** all of it.
- **Changed, because it could do harm:**
  - Delete believes Revit's answer to the commit. The source reported "Deleted" also when Revit had taken it back. A tag that is on several elements and lost one can't be deleted any more.
  - A tag that lost its element is only put on another when just one can be meant and the line has named it. It stays the same tag where Revit allows it. The source deleted it and made another one by the nearest element,
    or by the first thing that a ray hit, without asking.
  - Each tag is looked at again right before anything is done with it, and has to be where it was, on what it was on. Those that somebody else is editing are left alone.
  - Nothing is called lost without Revit saying that it is orphaned, while a workset is closed or a link isn't loaded, or when it could have been in a link inside a link.
- **Changed in what is found:** a room tag that prints "101?" counts; the source passed it. A partial "?" counts as wrong. A mark is compared as a whole word. A tag whose element could be on a closed workset, also in a
  link, or in a link inside a link, is never called lost. Keynotes and painted faces are told apart. A tag in a plan that is on several sheets in parts belongs to the sheet that shows it.
- **Changed in the run:** the scan goes in short steps, so that it can be stopped and shows how far it is. The source did it in one call.
- **Verification:** `tests/test_tag_doctor_rules.py` and `tests/test_tag_doctor_owners.py`; `tests/test_tag_doctor_run.py` on a stand-in for Revit; `tests/test_tag_doctor_page.py`; its Python but the
  window on pyRevit's IronPython on both .NET runtimes. **The port has not been run in Revit.**

## R30 - Sheet Export (2026-12-30)

- **Authorization:** Rob, 2026-12-30 ("absolutely yes"). MIT: no third-party code in it.
- **Source checkout:** `design-technology`, commit `59d4294a00abc9bcef94b193bee0c85322c6af7f`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R30). SHA-256:
  - `script.py`: `bfe65501a687323d59f1250861dd7441ab85dcbbe96ae46f0e0f4f88fc45ec49`
  - `adaptive_export_core.py`: `38f70a4214c8216e7db2ef9fd70e662d2d30567e07f01f749a9af9b973892e6d`
  - `adaptive_export_hang.py`: `581bdcddf268f0872247ecaf26bdfb5f75e4e6096b22385aea21188cf1b5ea8e`
  - `adaptive_export_preflight.py`: `cd7604f10f8d4ed020a6f762211b96d649cd5b7f9289017fa547392c37b9b51c`
  - `adaptive_export_runtime.py`: `730ab9c049d35d2e0801593ec7d30e6c89071438f46af0f4e64276568931b304`
  - `adaptive_export_ui.html`: `cbecb95168acb73c8db09b9dc285897b9a64495af0cfc439d513c5764ebe61f7`
- **Kept:** the open sheet, a set or a choice; PDF, DWG or both with the project's saved setups; names from any parameter, checked before anything is written; single names typed over; raster for a sheet, and by itself when
  vector fails; one DWG for each sheet; a combined PDF, also without single ones; a Stop between two files; giving up a format after three alike errors; the report; the note that tells after a freeze which sheet it was; folder and raster sheets
  remembered for each project.
- **Kept, because it was learned in Revit there** (2025) and is in no documentation: `FileName` only counts with `Combine`, and one sheet for each call makes that harmless; without it a `/` in a sheet's name fails; a page can't
  send a Stop while a call runs, so a run goes step by step; how a frozen Revit's journal ends; which files Revit writes beside a DWG.
- **Not taken:** qpdf, which the source ships, and its way out through a Python with PyPDF2 (ADR 0005: no programs of others). Combining is written anew: it copies pages byte for byte, and refuses a file that it doesn't understand
  completely. It was checked against qpdf 12.3 and MuPDF with 185 PDFs that Revit has made and about 520 of other programs, on Rob's computer; none of those files is in this repository.
- **Not taken, because it never worked:** raster by the settings of a view. The source reads `View.GraphicDisplayOptions` and `DisplayStyle.Raytrace`, which Revit 2022 to 2027 don't have, and hides the error. No sheet was ever set to raster by
  it. Revit itself makes a picture of the views that need it.
- **Changed, for other firms:** names and the standard setups are in `settings.json`, which a firm replaces. Rockwell's Aconex and ISO 19650 parameters and its "RG Plan" setup are not in it; the guide shows how to add such ones.
- **Changed, because a file could get lost or be the wrong one:**
  - **No file from before is deleted or written over.** Every file is made in a working folder of its own and looked at there. One that is in its place moves to `_Export Reports/Replaced <when>` and stays there. Rob decided that on
    2026-12-31, after three reviews had each found another way to lose a file that was hidden while a new one took its place, and deleted then. The source deletes a DWG first and then exports, and takes the only DWG that is new
    in the folder for the sheet's.
  - A DWG and the files that Revit writes with it take their places together or not at all. A note says before what is going to happen. After a freeze, the window says what is where, and moves nothing.
  - Nothing is replaced that the window hasn't said: not a file that comes into the folder or is changed while the run goes on, and beside a DWG only what the list has named.
  - The combined PDF is made from what Revit has written, as the run goes, on the user's own computer, and compared after it was copied. The source reads the files again from the folder, hours later. One that lacks a sheet is
    called "incomplete" and never replaces another one.
  - Single PDFs that nobody wants to have are made on the user's own computer and never get into the folder. In the source they replace those that are there, and are deleted then. When the combined one lacks a sheet, they go into a
    new folder of their own.
  - Only what the window has shown is exported, and a sheet that is renamed or revised while it runs is left out.
- **No `uuid` in it:** in IronPython it brings `ctypes`, which has harmed Revit on .NET 10 (found there, 2026-10-10).
- **Changed in the run:** what is on the sheets is looked up in short steps and not in one call. Errors count as alike without the names in them. A path that is too long for Windows is said before the run. A setup that says raster stays
  raster. Working folders that a frozen Revit left are put away the next time. A file that a virus scanner has for a moment is tried again. Sheets are in the order that people count in.
- **Changed in the window:** the statistics and the log are gone; each file's result is in the list. The report has all of it, in a folder of its own, always: it names folders and errors, and what is beside it goes to clients.
  CAD and point clouds are named once for all sheets and not in each row.
- **Verification:** `tests/test_sheet_export_combine.py`, `tests/test_sheet_export_names.py`; `tests/test_sheet_export_run.py` on a stand-in for Revit that writes real PDFs; `tests/test_sheet_export_page.py`; its Python on
  pyRevit's IronPython on both .NET runtimes, with the real file system. **The port has not been run in Revit.**

## R31 - Align Scope Box and Align Section Box (2026-12-30)

- **Authorization:** Rob, 2026-12-30. MIT: no third-party code in it.
- **Source checkout:** `design-technology`, commit `59d4294a00abc9bcef94b193bee0c85322c6af7f`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R31). SHA-256:
  - `AlignScopeBox.pushbutton/script.py`: `8555403f9265784333fbb693cbc192d40d1d9451b574ac25c49da90e65941b89`
  - `AlignSectionBox.pushbutton/script.py`: `d1011766c4279d8fae28781b069a2a535a47b61040f5840c4a7cf4bfc7a0f5e4`
  - `rg_align/core.py`: `1bb23d080b1b016c167ca9bedc40906a0fef6dbec956d6bcd87c9f8bcfbf7061`
  - `rg_align/revit.py`: `2a3769e3fdba78ea98c32e644130707ae65a2f51a5b2ab76f28405a93b67b67c`
- **Kept:** one click on a line, an edge or a face, Esc to go on to the links, one selected element without a click; curves by the line between their ends; the smallest turn, about the center; a reason for whatever has no direction in plan;
  an edge of a family is read as it lies in the family and in the model, and the click decides which it is.
- **Written anew:** the guide on the screen and the transactions are the kit's.
- **Changed:** to decide how a family's part lies, all places are tried that its geometry can have, also mirrored, in another family or in a drawing. The click has to be on it, up to its end, and in a plan its height
  isn't looked at, because Revit's documentation says that it means nothing. When that gives two answers or none, or when there are too many places to look at all of them, the tool asks for another click; the source takes
  the nearest. A reference plane counts by how it stands.
- **Changed around that:** a pinned scope box, one that somebody else is editing, a section box that follows a scope box, and a view that shows no scope boxes are said. The corners of the box are compared with where they
  should be, also after Revit has committed, and all is taken back when they aren't there. What Revit warns of is shown. Both tools say when the box is in line already; the source did for the section box only. The log of all
  clicks is not taken.
- **Verification:** `tests/test_align_boxes.py` on a stand-in for Revit; the Python on pyRevit's IronPython on both .NET runtimes. **The port has not been run in Revit.**

## R32 - 3D by Selection (2026-12-30)

- **Authorization:** Rob, 2026-12-30. MIT: no third-party code in it, and nothing from 3D by Workset and 3D by Scope Box, which are under the GPL (ADR 0011).
- **Source checkout:** `design-technology`, commit `bcaee468d7272f648b5eba4f0c9ec17fa614f541`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R32). SHA-256:
  - `script.py`: `ef6739bc4e040c539cdc2fbb700991b83517e9b78e4c861e6146acae7f52d85f`
  - `selection3d_core.py`: `ec963af33d6e03eb4823cde0d586f60156e3aa055273ee20df6717aa15b589a4`
  - `selection3d_revit.py`: `527b2e7db1e348fe70bb70454433133a98e7cb4cb604784366efdee96cbee1bb`
- **Kept:** what is selected already, or a selection with Esc to go on to the links; adding more from the window; the names that rooms and users give; the offset in the project's units; a box that is nowhere flat; how high a room
  really is; no view template; the view opens, with all of it in sight.
- **Changed, for other firms:** the source has two purposes, Working and Coordination, which stand for two values of two of Rockwell's browser parameters and for words in the names of view types. The port reads the folders that
  the project's own 3D views are in, and makes the new view like the ones there. It needs no settings.
- **Changed:** grids, levels, tags and lines on a view are left out. In the source, a grid in the selection makes the box as large as the building. A tag or a line without a shape in 3D isn't given the flat box that it has in the
  open view.
- **Verification:** `tests/test_selection_3d.py` on a stand-in for Revit; `tests/test_selection_3d_page.py`; its Python on pyRevit's IronPython on both .NET runtimes. **The port has not been run in Revit.**

## R33 - Curve Boolean (2026-12-30)

- **Authorization:** Rob, 2026-12-30. MIT: no third-party code in it.
- **Source checkout:** `design-technology`, commit `59d4294a00abc9bcef94b193bee0c85322c6af7f`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R33). SHA-256:
  - `script.py`: `630cd35d8dcde9fb5d040be58388cc47e84b7733107ffb3de39434b3a6a0ef7a`
  - `boolean_geometry.py`: `3e323a44bd69dbe3c5c306dfe5837dd61a7644eab65a564f1edc0942966f073e`
  - `offset_geometry.py`: `0eddf35496aa300e73a2ded64b70adb6e4645f183e49a5073241b194c5136d5d`
  - `revit_adapter.py`: `7d59e2ce564ee8810d64ca7334a02c507c7ce9aec5ca7dc7dc0b2a9175a43ee6`
- **Kept, and repaired where reviews and tests found it wrong:** the geometry that finds the regions and follows their edges. Lines, arcs and ellipses stay exact. In the source, a side and the round corner after it are taken for two curves that touch
  "ambiguously" at most angles (262 of 400 random drawings with round corners and waves were refused; none is now); two outlines that nearly touch become each other's holes; a line between an outline and a hole is drawn twice; a line that begins far
  away can miss a small circle; and pieces stay cut where another curve has met them.
- **Kept:** up to 200 curves of one kind on one plane; regions that are taken in and out by a click; lines, filled regions and masking regions; a type for all regions and others for single ones; combining; an offset by Revit; the line around
  regions; deleting the selected curves when asked to, and never anything that hangs on them.
- **Not taken:** picking regions in Revit's own view, and the preview that is drawn there with DirectContext3D. The window has a drawing that is panned and zoomed instead. A fill is shown by its color and not by its pattern.
- **Written anew:** new lines are drawn by the kit, as in Segment Slicer, so that they also take over worksets, reference settings and family parameters.
- **Changed:** Revit's warnings are shown, and only errors take the result back. The source took everything back at any warning but the one about overlapping lines. An offset so large that a small shape comes out turned around is refused.
  When curves change in Revit while the window is open, their regions are shown again; the source asked to start over. What was chosen is remembered. An offset is matched with the original edge by edge. The result is looked at
  once Revit has saved it, and taken back when it isn't what was shown.
- **Verification:** `tests/test_curve_boolean.py`, also with random drawings that are measured by throwing darts, on a stand-in for Revit; `tests/test_curve_boolean_page.py`; its Python on pyRevit's IronPython on both .NET runtimes. **The
  port has not been run in Revit.**

## R34 - Custom Spot Elevation (2026-12-30)

- **Authorization:** Rob, 2026-12-30. MIT: no third-party code in it.
- **Source checkout:** `design-technology`, commit `59d4294a00abc9bcef94b193bee0c85322c6af7f`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R34). SHA-256:
  - `script.py`: `7338b0997fb2592d94fe17bd6b6cd39834ff4136375833365697b8c8c74f9f92`
  - `auto_spot_model.py`: `9337350046bf797edb847e9cd5b24308ff02a2b4e9deb7639690753426dc0f6a`
  - `auto_spot_rules.py`: `a40a2e5b65077a4970e63725adb51d7d1039859406969d0143cd23a5c687cc3f`
  - `spot_core.py`: `e477ea20419ac6aee2076e14b68678625804cee0d06ce0a03867987da28cf2ba`
  - `spot_references.py`: `47e0cdfd78203669254830d25f2d255451a28897affcf819ae45ce407b7fe25c`
- **Kept:** only in elevations and sections; two clicks and then one window; labels that fit the family, the type and the category of what was clicked; T.O. and B.O.; a search that takes new labels, too; the level of the element; trying it out before the window opens;
  other faces and edges near the click when Revit can't measure on the one that was clicked; a label that is level with the point, on a shoulder of 3/8 in; a label that is new is a copy of a text in the symbol's family, with a Yes/No
  parameter and a type of its own.
- **Changed, for other firms:** the labels and rules are in `labels.json`, which a workspace replaces. The source's notes on where they come from are left out. It works with every symbol for spot elevations, and
  says why when no label can be added to one.
- **Changed:** the window makes the spot elevation while it is open, so that a refusal costs no clicks. The window shows the label and the number as they will be, and says before that a label is new. When the symbol has a label only with a
  prefix, that prefix is chosen. Revit's warnings are shown. The symbol's family is read, so that a label is what a type shows and not what it is called, and the window says before the press when a symbol takes no new ones. In the
  source, a spot elevation without a label shows the one that its type has. What Revit refuses without a word, a symbol, an arrowhead or a level, is looked up afterwards. A face or an edge near the click has to be within half an inch in
  height. Numbers are written as the type writes them.
- **Verification:** `tests/test_spot_elevation.py` on a stand-in for Revit; `tests/test_spot_elevation_page.py`; its Python on pyRevit's IronPython on both .NET runtimes. **The port has not been run in Revit.**

## R35 - Level Pair, Add Finish Levels and Add Slab Levels (2026-12-31)

- **Authorization:** Rob, 2026-12-30 ("yes, but we need to figure out how to make these settings so any firm could adapt") and 2026-12-31, for the way they are settings now ([design](specs/revit-standards.md)). MIT: no third-party code in it.
- **Source checkout:** `design-technology`, commit `59d4294a00abc9bcef94b193bee0c85322c6af7f`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R35). SHA-256:
  - `DuoLevel.pushbutton/duo_model.py`: `23e0c9ecb77b831e8d974bd6c8ba90a0f547d1d66891d594c9b7126ef87bee89`
  - `DuoLevel.pushbutton/script.py`: `e590681673b89e1e7f4efa8a63acf0149389d0a8317055826d920f00ad34826b`
  - `FFL-Level.pushbutton/script.py`: `19ca11f3423958b8eac72dbb1c54e18f57cb04174e4d6e15f02139a6b1a71e55`
  - `TOS-Level.pushbutton/script.py`: `b288b7cc7a0f2c039d18a4f843be1b8399c63d430737135ad65f87d9f40a764d`
  - `rg_levels/adopt_flow.py`: `0c9e2c5481f37baa75a76e68f33856eb9e15a2f5ab882de4c871bfdf998f18fb`
  - `rg_levels/borrow.py`: `7f28a2473f47334342ad00fda2c034e703095341dc3b23846ee4cadfdb4aa02e`
  - `rg_levels/naming.py`: `92b675f8ed21e2efe4dccee8986f05ac7293176557f91f0f99d86c559b46acda`
  - `rg_levels/pick_source.py`: `89fddfd12a4c94ee5e5e3632e8dba413c8f48c4d0fc2e269dfb63689652912f3`
  - `rg_levels/planning.py`: `080c640596cc101e12d4945a9ef1b82d91ba0273541e450441b97fddede3d9df`
  - `rg_levels/report.py`: `9e91adb83926d711b98e87bb609ebfdbef0f027674aa3058b19258aea77f3cf3`
  - `rg_levels/revit_ops.py`: `ef8410098efe16c908da0ca3b7e7907bc2748697c6d556fb96756e206191ee21`
- **Kept:** how names are read, and which level here stands for a linked one; the head by a word in its name; the other level of a floor that is found or made; existing levels that never move; a copy of the linked level that one here
  monitors, because it has the architect's extents; one step in Undo, in which a floor that fails costs the others nothing; plan views that are named like a level; borrowing before anything is written; Copy/Monitor as the other way.
- **Changed, for other firms:** names, words for the heads, the global parameter and the workset are the firm's, in `firm.json`, and a project can have its own, in a hidden record. Rockwell's "(HOST WALLS & DOORS)" isn't in Formwork. A project
  without the global parameter can use another one, have one made, or do with a typed distance.
- **Changed:** what will happen is in one window before anything is written. In the source, a question comes before it and a report after it. Level Pair and the other two have that window together.
- **Changed:** a level head that comes along with a level of a linked model is taken out again when no level has it in the end. The source leaves it there, and says so.
- **Changed:** when a level that was there before isn't where it was in the end, everything is taken back, and not only one floor. That goes for all levels in the project.
- **Changed:** a level here only stands for a linked one at the same height. Revit says which model a level monitors, and not which level in it. The source also took one with a similar name at another height, and said so.
- **Changed:** a name that the tool makes has to be one that it can read again, and a floor has one finish level and one slab level: a second one is refused.
- **Verification:** `tests/test_level_tools_rules.py`; `tests/test_level_tools_run.py` on a stand-in for Revit; `tests/test_level_tools_page.py`; `tests/test_revit_standards.py` for the names; its Python on pyRevit's IronPython on both .NET runtimes.
  **The port has not been run in Revit.**

## R36 - Show Own Grids & Levels Only (2026-12-31)

- **Authorization:** Rob, 2026-12-30 ("yes, but needs to be able to be adapted for other firms' settings") and 2026-12-31, for the way ([design](specs/revit-standards.md)). MIT: no third-party code in it.
- **Source checkout:** `design-technology`, commit `59d4294a00abc9bcef94b193bee0c85322c6af7f`. Every file and where it
  went is in [source-parity.json](source-parity.json) (entry R36). SHA-256:
  - `cleanup_dialog.py`: `61ec11ce27320d41e92af4631d2b774a595b9e664e7e0dccccc3684fb5c7cbd9`
  - `script.py`: `55a67fa848cd52d27efe958eeeff553c886b8a41aee0172f32486ba5ca5765d8`
- **Kept:** grids, levels or both; a workset that is there or a new one, and moving the project's grids and levels to it; a filter that is made or changed; view templates that are chosen from a list.
- **Changed, for other firms:** the firm's short name is on the button, in the new workset and in the filter. Rockwell's are "RG-Levels and Grids" and "03-COO_Hide Non-RG Levels & Grids". The workset that it begins with is the one from
  `revit_standards` or the project's own, and the project remembers a new one, so that the level tools put levels there.
- **Changed:** the window looks into the linked models and says which have a workset of the same name. Revit goes by that name, so their grids would still show. The source doesn't say it. An investigation in design-technology
  (2026-09-15) found it for rules on text; this filter has a number, as the source's does, so it is the first thing to look at in Revit.
- **Changed:** the window says when a filter of that name is there, and which views have it, and which view templates leave filters to their views. Those changed nothing without a word in the source.
- **Changed:** grids and levels move all or not at all, and not when an older view filter would hide them on their new workset. In the source, what couldn't move stayed behind, and was hidden.
  The window names the views that don't show the workset.
- **Not taken:** two filters at once, one for grids and one for levels. Run the tool twice: each has a name of its own.
- **Changed:** each view template is a transaction of its own, and all of it is one step in Undo. What somebody else is editing is found out before.
- **Verification:** `tests/test_own_grids.py` on a stand-in for Revit; `tests/test_own_grids_page.py`; its Python compiled on pyRevit's IronPython on both .NET runtimes. **The port has not been run in Revit.**

## Not imported (remaining material)

Rockwell Group `design-technology` repository: beyond R05 to R36, reference only
(ADR 0005). From the BIMxBert ZIP: React/JSX components,
provisional XAML, uploads (RGDT sources), PDFs, exploratory boards, and
`support.js`.
