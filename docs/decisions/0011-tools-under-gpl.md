# ADR 0011 - Some tools are under GPL-3.0; Formwork stays MIT

Status: **accepted** (Rob, 2026-12-27). Replaces the plan to rewrite Pattern Studio's
engine.

## Context

Formwork is MIT. Seven tools in the source toolbar are built on GPL-3.0 code:

| Tool | Built on |
| --- | --- |
| Pattern Studio | pyRevit's Make Pattern |
| Reload | pyRevit |
| Copy Filters, 3D by Workset | EF-Tools |
| Renumber Along Path, Legend Labels, InPlace to Loadable | pyChilizer |

GPL-3.0 code cannot be given out under MIT. The tools were left out for that reason, and
Pattern Studio's engine was being rewritten from a specification.

Rob did not want the engine replaced and asked whether the license could change instead. The
choice was one license for all of Formwork, or a license per tool.

## Decision

**Each of these tools is under GPL-3.0-only. Everything else in Formwork stays MIT.**

- A licensed tool, or two that share their code, is one folder of templates with a `LICENSE.md`, and every file in it carries an
  SPDX line.
- What it generates is one pushbutton folder with the full license text (`LICENSE.txt`) and a
  notice naming the original work, its author, the revision, and what was changed
  (`NOTICE.txt`). The workspace's `THIRD_PARTY_NOTICES.md` lists the licensed tools a firm turned
  on.
- The original author is named in the button's tooltip and in the tool's guide.
- A licensed tool may use the shared kit, because MIT code may go into a GPL tool. **Nothing
  outside its folder may use code from it.** `tests/test_tool_licenses.py` checks this.
- Each is opt-in. A firm that turns none on gets a toolbar with no GPL code in it.

"Only", not "or later", because pyRevit states version 3.0 without offering later versions.

## Consequences

- A firm can use these tools internally without conditions. A firm that gives one to someone else
  must pass on its source, license and notice.
- Nobody, Rob included, can sell a closed version of these seven tools. The rest of Formwork is not
  affected.
- A published engine package ([ADR 0009](0009-engine-distribution.md)) would contain both, so its
  license has to read `MIT AND GPL-3.0-only`.
- Tools credited to people whose license is unknown still need their permission. This decision does
  not cover them. For now those are Shuang Bi's (the Mask View buttons).
- The rewritten engine stays on `robmintzes/pattern-engine`, unmerged, in case an MIT Pattern Studio
  is ever wanted. Anyone who has since read the GPL engine should not work on it.

## Amendment, 2026-12-29

Six tools credit Junho Lee: Legend Labels, 3D by Workset, 3D by Scope Box, Tag Doctor, Replace Element and
BIM Help. Compared line by line on 2026-12-27, none of Junho's code is in today's versions, which were
rewritten since. Rob decided on 2026-12-29 that they may be ported on that basis, and that the credit stays.
Legend Labels and 3D by Workset are under GPL-3.0-only all the same, because of what they were built on. So is
3D by Scope Box, because it is one tool with 3D by Workset.

This records how the licenses are understood here. It is not legal advice.
