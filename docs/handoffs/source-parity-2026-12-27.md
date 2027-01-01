# Source parity and tool ports

Merged to `main` on Rob's word: PRs #11, #12, #14 to #29 and #31 to #34 on 2026-12-29, and #35 and #36 on 2026-12-30, with merge commits, so the commit ids in the records stay
valid. That was the first wave, 21 buttons. PR #40 (a name that Revit 2022 lacks) followed on 2026-12-30, and the second wave on 2027-01-01: #44, #45, #47 to #50, and #37 last. Nothing that Rob has cleared is left to port.

## Goal

Rob, 2026-12-27: port more of the design-technology test toolbar to the BIMxBert design,
keep already ported tools in step with their source, and involve GPT and Gemini models.
The tools are eventually for other firms, so ports keep full Revit behavior.

## Scope decisions

- Parity is one way: design-technology to Formwork. Nothing is written there.
- **Under GPL-3.0-only, one folder each** (Rob, 2026-12-27, [ADR 0011](../decisions/0011-tools-under-gpl.md)):
  Pattern Studio and Reload (pyRevit); Renumber Along Path, Legend Labels, InPlace to Loadable
  (pyChilizer); Copy Filters, 3D by Workset (EF-Tools). The rest of Formwork stays MIT.
- **The six tools that credit Junho Lee are cleared** (Rob, 2026-12-29; ADR 0011 has the reason): Legend Labels, 3D by Workset, 3D by Scope
  Box, Tag Doctor, Replace Element and BIM Help. The credit stays. The two 3D tools share one library, so both go under GPL-3.0-only. Their view
  type ("3D View Coordination") and browser parameters are Rockwell's and have to become the firm's own setting.
- **Left out for now:** the Mask View buttons (Shuang Bi), with no permission recorded. Not compared.
- **Pattern Studio is in,** with pyRevit's engine as it is. A clean-room replacement was started
  and stopped the same day; it stays on `robmintzes/pattern-engine`, unmerged.

## The second wave

Rob, 2026-12-30, on the 15 buttons that were left:

- **Go:** Sheet Export ("absolutely yes"), Align Scope Box and Align Section Box, 3D by Selection, Curve Boolean, Custom Spot Elevation, the level tools (FFL/TOS Pair, Create FFL, Create TOS), Show RG Grids & Levels Only.
- **With a condition:** for the level tools and the grids one, Rockwell's names, level heads, offset parameter and workset have to become settings that any firm can adapt. Rob approved the way on 2026-12-31: a step
  "Revit standards" in the setup wizard, and what is different in a project is kept in that project ([design](../product/specs/revit-standards.md)).
- **Not ready, wait for Rob:** Template Modifier, Move View, Align Viewport, Model Exporter, Wall Studio.
- One pull request for each tool or pair. Order: the Align pair, 3D by Selection, Curve Boolean, Custom Spot Elevation, the level tools with the Revit standards, Show Own Grids & Levels Only, Sheet Export.

## State

- `tools/source_parity.py` compares every ported file with its pin; the map is
  `docs/product/source-parity.json`.
- The window host runs beside pyRevit 7's own WebView2 (FOUNDATION_SPEC 8.5, R09). The old
  host failed in three of eight preload orders on pyRevit's engine; the new one passes all.
- `tests/test_web_host_ironpython.py` runs generated code on pyRevit's IronPython, on both
  .NET runtimes, with a real off-screen browser. It says nothing about the Revit API.

## Open

1. **Live runs, ready to do, on throwaway models.** `D:/Live Check/BIMxBert` holds `main` at `a80005b` (2027-01-01, both waves, 31 tools), and Rob's pyRevit
   loads that folder (settings backed up beside the original as
   `pyRevit_config.ini.bak-2026-12-27-before-bimxbert-live-check`). In Revit 2024 to 2027: Web Tool
   Demo first, then Array Along Path, Copy Filters, InPlace to Loadable, Renumber Along Path,
   Spline to Arcs, Segment Slicer, Grid Bubbles, Bulk Crop Adjust, Copy Scope Boxes, Material Legend, Type Mark Sync, Materials
   Batch, Auto Tag, Legend Labels, the two 3D tools, Replace Element, Tag Doctor, BIM Help, Pattern Studio and Reload. Each tool's list is at the end of its guide (`docs/toolbar/tools/` there). Nothing generated here has run
   in Revit yet. Of the second wave, two questions come first, because a tool stands on each: which level of a floor moves when the global parameter changes (12 below), and whether a filter on a workset goes
   by its name in linked models (13 below). GPT's late reviews of the last four tools (2026-12-28) said yes to throwaway models and no to real projects; their
   findings are fixed, and no other model has seen those fixes.
2. **Undo in a workshared project** is to be measured there, too. Once, on a Revit 2022 cloud model, a commit that borrowed an
   element cleared the undo history. Every tool but Type Mark Sync says that one Undo takes everything back. Rob, 2026-12-28:
   change that line if it is known to be wrong. It isn't yet, so it stays.
3. Bugs that the source tools share are reported in design-technology: Array Along Path #874, Copy Filters #875, Segment Slicer
   #877, InPlace to Loadable #878, Renumber Along Path #879, Grid Bubbles #880, Bulk Crop Adjust #881, Copy Scope Boxes #882,
   Spline to Arcs #883, Material Legend #885, Type Mark Sync #886, Materials Batch #887,
   Auto Tag #888, Legend Labels #889, Replace Element #890, Tag Doctor #891. Rob gives #877 to an agent there: Revit 2027 has
   no `Curve.Intersect` that the source calls, and in any year it can delete on the wrong side of a boundary.
4. **The last code reviews** (Rob's word, 2026-12-29), of the fixes that nobody had seen, at `df91075`. What they found is fixed (PR #35). No other
   model has seen these fixes. They are small, and the advice to Rob is to go on in Revit now: another review can't replace that.
   - Auto Tag (Gemini 4 Neon): yes to a real project, after the live checks. Four small findings.
   - Materials Batch (Claude Fable 5.2): yes to a real project, after two live checks: that the real Excel passes the comparison of each new version, which our own test
     with Excel shows by now, and that `HasAllChangesFromCentral` answers on the firm's kind of central model. If it raises there, no material can be made in such a project.
   - Legend Labels (Fable): no before one fix, which is made: a copy of an edited label went when its component had nothing to say.
   - Tag Doctor (GPT-6.3 Astra): no before four fixes, which are made: it could delete a tag that Revit doesn't call orphaned, and make a tag again that somebody had
     hidden in a part of a plan.
5. **Legend Labels:**
   In Revit, look first at a duplicated legend with a swapped component, and at labels above their components.
   **Also done:** 3D by Workset and 3D by Scope Box, which are one tool with two buttons. In Revit, look first at a section box of a scope box that is turned, and at a
   project whose Project Browser is sorted by texts. Replace Element, which deletes elements: in Revit, look first at the
   height of a new one on a level that isn't at zero, at a light on the face of a ceiling, at a tag on two elements, and at a yes/no that is off. Tag Doctor, the last of the six
   that Rob cleared.

   **Tag Doctor** can delete tags, so it is the one to be careful with. In Revit, look first at: a tag of an element in a link, in a
   closed workset and in a link inside a link (none of them may be offered for deletion); a tag with two elements of which one is gone; whether Refresh changes a
   “?” at all; and how long Revit takes to open a sheet, because the times that the window gives are an estimate that has never met Revit.
   **Whose links** (Rob, 2026-12-30: build it as proposed, and a material tag on another firm's model is "worth a look"). It compares each link with the open project, shows the guess with its reason and a
   switch, keeps the answer on this computer, and asks where there is nothing to go by. The guessing has met no real project yet: that is the first thing to look at in Revit, with links of several
   consultants. The limits, and the words that say nothing of a firm, are at the top of `owners.py.tmpl`.

6. Copy Filters shares no code with EF-Tools' original, only its credit and history. It is under GPL-3.0-only as
   decided; whether to make it MIT is Rob's to say. Its template inventory, planner and runner would suit other
   view-template tools, which is when the question starts to matter. Rob asked for the pros and cons of moving all of
   Formwork to GPL-3.0; the advice given was to keep the split (it would reach the tools firms build on the kit, and
   is hard to undo).
7. **Sheet Export** (R30, PR #37) writes and replaces files that go to clients. Three reviews of its code each found new ways to lose a file from before, all of them because the tool hid it, put the new one in its place and then
   deleted it. On Rob's word of 2026-12-31 it works in another way: files only ever move, never over another one, and one from before stays in `_Export Reports/Replaced <when>`. A fourth review tried that with 300 sheets: all 901 files
   from before were there afterwards, byte for byte. It still found nine holes for the case that a connection breaks, or somebody else writes, at just the wrong moment. All are fixed, with a test for each. **No other model has seen
   those last fixes.** In Revit, begin with an empty folder, then a copy of an issued set. The original has the bugs of the first reviews: design-technology #894.
8. **Align Scope Box and Align Section Box:** no other model has seen the fixes of the second round. In Revit, look first at a wall in a family that is mirrored, at a line in a linked drawing, and at
   what the grids and crops of a scope box do when it turns. The original chooses the wrong direction in the same cases: design-technology #895.
9. **3D by Selection:** in Revit, look first at whether the new view lands beside the others in the Project Browser, at a browser with a filter, and at a room under a slanted wall.
10. **Curve Boolean** can delete the curves that were selected. Both reviews of its code found ways to lose some, and all are fixed, with a test for each. No other model has seen the fixes of the second round. The geometry was tried
   on 13,500 made-up drawings: turned, in another order and drawn the other way around, each gives the same regions, but for one that is refused at one angle. The original refuses about a fifth of such drawings, and most round corners at an odd angle:
   design-technology #896. In Revit, begin with a copy, lines, and "Delete the curves I selected".
11. **Custom Spot Elevation** adds a label to the family of the spot symbol when the user asks for one that isn't there. It only can when the family is made like Rockwell's: each label a text that a Yes/No parameter of the type shows. With any other
   symbol, it offers the labels that are there. In Revit, look first at Rockwell's symbol with a label that is new, at the time that reading the symbol takes, and at the number in the window against the one on the drawing. No other model has seen the fixes
   of the second round, of the code or of the page.
12. **Level Pair, Add Finish Levels, Add Slab Levels** (R35, PR #49): names, heads, global parameter and workset are the firm's now, set in the wizard, and a project can differ. In Revit,
   look first at which level of a floor moves when the global parameter changes: if it can be the older one even when it is pinned, the dimension between them has to go. Then at whether the hidden record with a project's names survives
   synchronizing, and at the length of the copied levels.
13. **Show Own Grids & Levels Only** (R36, PR #50): in Revit, look first at whether a filter on a workset goes by its name in linked models. All of the tool stands on that.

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
- 2026-12-29: PRs #11 to #27 merged. Third reviews of Materials Batch and Auto Tag by GPT-6.3 Astra; the fixes by two Claude Opus 5.6 builders, read and merged
  by the coordinating Opus.
- 2026-12-29: Legend Labels. The Python side, the stand-in Revit and the fixes by Opus; the page and its fixes after the review by two Claude Sonnet 5.6 builders. Code
  reviewed by GPT-6.3 Astra (both rounds) and Gemini 4 Neon; interface by Claude Fable 5.2 (both rounds, yes to staff
  on a copy of a project).
- 2026-12-29: 3D by Workset and 3D by Scope Box. The Python side, the stand-in Revit and the fixes by Opus; the page and its fixes by two Claude Sonnet 5.6 builders. Code reviewed by
  Gemini 4 Neon and by Claude Fable 5.2, which stood in for GPT-6.3 Astra at its usage limit; interface by Claude Fable 5.2.
- 2026-12-29: found on the way, and fixed in PR #28: Auto Tag and Copy Filters imported from WPF before pyrevit had loaded it, so they didn't open as the first button of a session.
- 2026-12-29: BIM Help by Opus; reviewed by Gemini Helium. A firm sets its help address and its form in `identity.links`; the BIMxBert profile has neither, because the repository is public.
- 2026-12-29: Replace Element. The Python side, the stand-in Revit and the fixes by Opus; the page by a Claude Sonnet 5.6 builder. Code reviewed by Gemini 4 Neon (both rounds) and by
  Claude Fable 5.2, which stood in for GPT-6.3 Astra at its usage limit; interface by Claude Fable 5.2 (yes to staff on a copy of a project, after four fixes, which are made). The
  fixes of the last code round and of the interface review have been seen by no other model.
- 2026-12-29: Tag Doctor. The Python side, the stand-in Revit and the fixes by Opus; the page and its fixes after the review by two Claude Sonnet 5.6 builders. Code reviewed by
  Gemini 4 Neon and, back from its limit, GPT-6.3 Astra, 16 and 12 findings, all fixed; interface by Claude Fable 5.2, 15 findings. The fixes of the second code
  round and of the interface review have been seen by no other model.
- 2026-12-29: PRs #28, #29 and #31 to #34 merged. Last code reviews of four tools: Tag Doctor by GPT-6.3 Astra (7 findings), Auto Tag by Gemini 4 Neon (4), Legend Labels
  (3) and Materials Batch (3) by Claude Fable 5.2. 15 of the 17 fixed by Opus; the other two are a guess about Revit that is on the live list, and a cosmetic one.
- 2026-12-30: PR #35 merged, and the Live Check folder made anew from it. Tag Doctor: whose model a link is, by Opus. Code reviewed by Gemini 4 Neon (5 findings, most of them a
  convincing guess that was wrong), interface by Claude Fable 5.2 (9 findings); all fixed but one small one, about forced colors. Fable's re-check found 6 more, all in the guess or the
  words around it, fixed with tests. No other model has seen those last fixes.
- 2026-12-30: Align Scope Box and Align Section Box, which are one tool with two buttons and have no window. All of it by Opus. Code reviewed by GPT-6.3 Astra (both rounds) and Gemini 4 Neon.
- 2026-12-30: 3D by Selection. The Python side, the stand-in Revit and the fixes by Opus; the page by Claude Sonnet 5.6. Code reviewed by GPT-6.3 Astra (both rounds) and Gemini 4 Neon; interface by Claude Fable 5.2.
- 2026-12-30: Curve Boolean. The geometry from the source, repaired and with other tests; the Revit side, the stand-in Revit and the fixes by Opus; the page by Claude Sonnet 5.6. Code reviewed by GPT-6.3 Astra (both rounds) and Gemini 4 Neon;
  interface by Claude Fable 5.2 (both rounds). Astra and Neon found that five merged tools ask Revit 2022 for something that it doesn't have: PR #40.
- 2026-12-30: Custom Spot Elevation. The Python side, the stand-in Revit and the fixes by Opus; the page by Claude Sonnet 5.6, and its changes after the reviews by a second Sonnet. Code reviewed by GPT-6.3 Astra (both rounds) and Gemini 4 Neon; interface by
  Claude Fable 5.2 (both rounds).
- 2026-12-31: Revit standards (the wizard's step, `firm.json`, the project's own record) and the three level tools. The design by Opus, approved by Rob; the Python side, the stand-in Revit and the fixes by Opus; the page by Claude Sonnet 5.6. Code
  reviewed by GPT-6.3 Astra (both rounds, 12 and 8 findings) and Gemini 4 Neon (11); interface by Claude Fable 5.2 (both rounds). Both code reviewers said no to the first version. No other model has seen the fixes of the second code round.
- 2026-12-31: Show Own Grids & Levels Only. The Python side, the stand-in Revit and the fixes by Opus; the page by a second Claude Sonnet 5.6. Code reviewed by GPT-6.3 Astra (both rounds, 8 and 5 findings) and Gemini 4 Neon (11); interface by
  Claude Fable 5.2 (both rounds). Both code reviewers said no to the first version. No other model has seen the fixes of the second code round.
- 2026-12-30: Sheet Export. The Python side, with its own PDF combiner, the stand-in Revit and the fixes by Opus; the page by Claude Sonnet 5.6, and its changes after the first
  interface review by a second Sonnet. Code reviewed by GPT-6.3 Astra (both rounds) and Gemini 4 Neon; interface by Claude Fable 5.2 (both rounds).
- 2026-12-31: Sheet Export, once more. Third review of the code by GPT-6.3 Astra (11 findings), the new way of replacing files by Opus on Rob's word, a fourth review by Astra (9 findings, all fixed); the page's part of it by Claude
  Sonnet 5.6.
