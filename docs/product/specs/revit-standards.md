# Revit standards: what a firm sets once, and a project can change

Status: approved by Rob on 2026-12-31 ("yes to all"), being built. License: MIT.

## Why

Four tools in the source toolbar know Rockwell by heart: how its levels are named, which level heads it has, what its global parameter is called, and on which workset its grids are. They only work for Rockwell. Rob, 2026-12-30:
"yes, but we need to figure out how to make these settings so any firm could adapt". And on 2026-12-31: "can't there be some mechanism for a firm to choose this as part of some sort of larger setup process?"

So these values become the firm's, asked in the setup wizard. A project that does it differently can say so in Revit, once, for everybody who works in it.

## The three layers

| Layer | Where it is | Who sets it |
| --- | --- | --- |
| Formwork's own | the engine | nobody: they are what a firm gets that doesn't answer |
| The firm's | `firm.json`, `revit_standards` | the BIM manager, in the wizard's step "Revit standards" |
| The project's | a hidden record in the Revit project | anybody in the project, with "Change for this project" in a tool's window |

A tool asks one module, `standards.py` in the kit, and gets the project's value when there is one, or else the firm's.
The window always says which of the two it is.

## The settings

All of them are optional.

| Setting | In `revit_standards.levels` | Formwork's own | What it is for |
| --- | --- | --- | --- |
| Name of a finish level | `finish_name` | `{floor} FFL` | `{floor}` stands for "Level 2", and is in it once |
| Name of a slab level | `slab_name` | `{floor} TOS` | the same, and another name than the first |
| Head of a finish level | `finish_head` | `AFF` | a word in the name of the level type |
| Head of a slab level | `slab_head` | `TOS` | the same |
| Global parameter | `distance_parameter` | `Finish Floor Offset` | how far the slab is below the finish |
| Workset | `workset` | `Shared Levels and Grids` | where levels and grids belong |

Rockwell's "TOS (HOST WALLS & DOORS)" is an answer that Rockwell gives, in its own file. It is nowhere in Formwork.

**Which level is which.** A name is read by the firm's and the project's own patterns first, and then by what the trade writes in general: FFL, F.F.L., FF, FIN, FIN FLR and FINISH FLOOR for the finish; TOS, T.O.S., T.O. SLAB, TOP OF SLAB,
T.O. STRUCTURE, SSL and STRUCT for the slab, before the floor's name or after it. A name with words of both says nothing. An architect's linked model rarely follows our patterns.

## The distance

Rob, 2026-12-31, on typing it: "sure, we can use this as some sort of fallback solution. We can check to see if they have any sort of global parameter in the model/template, or perhaps if they would like to establish one."

1. The project has a global parameter of that name, it is a length, it is more than nothing, and it doesn't just report a dimension: that is the distance. New pairs get a dimension with that label, so that they follow when it changes.
2. It has none, but other global parameters that are lengths: the window offers them. The one that is chosen is remembered in the project.
3. It has none at all: the window offers to make one, with the name from the standards and the distance that is typed.
4. Neither: the typed distance is used for this time. There is no dimension, and the window says that the levels aren't tied to each other.

A parameter that is there but isn't a length, or is zero, is said and never changed.

## The project's record

One text field in Extensible Storage, on an element of its own that Revit shows nowhere (`DataStorage`). It only has what differs from the firm's, and the rest
follows when the firm changes it. Every toolbar made with Formwork uses the same schema, so what a project has said counts for two firms in it alike, and stays when the other one writes. What it hasn't said is each firm's own. A record that
can't be read, or is from a newer version, counts as none, and the window says so. Nothing writes over it but somebody who saves names for the project on purpose. Writing it is a step of its own in Undo. In a workshared project it can belong to somebody else for the moment: then the window says who.

## The tools

| Here | In the source | What it does |
| --- | --- | --- |
| Level Pair | FFL/TOS Level Pair | a new finish level and a new slab level, with the extents of a level that is there |
| Add Finish Levels | Create FFL Level | slab levels get the name and the head, and a finish level above each |
| Add Slab Levels | Create TOS Level | the mirror of it |
| Show *short name* Grids & Levels Only | Show RG Grids & Levels Only | view filters that hide all grids and levels that aren't ours, in chosen view templates |

The first three are one folder with three buttons and one window. What will happen stands in a list before anything is written: this replaces the source's questions before it and its report after it.

**The grids tool and the workset's name.** Revit decides by the *name* of the workset, also for what is in a linked model. "Shared Levels and Grids" is the name that Revit itself gives, so consultants' models have it, too, and their
grids would count as ours. The tool looks for that name in the loaded links, says which have it, and offers a workset with the firm's short name ("BIMxBert Levels and Grids"), to move our grids and levels there, and to remember it in the
project.

## What stays as it is in the source

- Existing levels are never moved. The elevations of all levels in the project are read again after writing, and everything is taken back when one has moved.
- One floor that can't be done costs the others nothing. It is all one step in Undo.
- A level that monitors a linked one keeps doing so. New ones aren't meant to, and the window says it. Whether Revit gives a copy what its original monitors, nobody has found out yet: when it does, the tool says so, with what to press. It isn't a reason to take the levels back.
- In a workshared project, what somebody else has is found out before anything is written.
- Plan views that are named exactly like a level can be renamed with it, when asked to.

## In what order

1. `robmintzes/revit-standards`: this file, `firm.json`, the schema, the wizard's step and the kit's module. No tool yet.
2. `robmintzes/level-tools`: the three level tools.
3. `robmintzes/firm-grids`: the grids tool.

Each is a pull request of its own, on top of the one before. All three write into projects, so each gets two reviewers.

## Alternatives that were not chosen

- **Settings in a file beside each tool,** as Custom Spot Elevation and Sheet Export have them: fine for a list of labels, but the same name for four tools would be in four files, and a BIM manager would have to edit JSON.
- **Reading the standard from the project alone,** without a firm's answer: the first level of a new project has nothing to be read from.
- **The project's differences in a file on the user's computer:** the next person in the same project would name levels in another way.

## To find out in Revit

- Does the record survive synchronizing, a detached copy, and an upgrade to the next version? Does Transfer Project Standards leave it alone?
- Is a labeled dimension enough for both levels to follow the global parameter? And which of the two moves then? Both reviewers of the code asked that, and neither could tell. Until somebody has looked, the tools say: pin the one that has to stay.
- Does a filter on the workset's name really match grids in a linked model by the name there? It was found in `design-technology` (2026-09-15), and not tried by this project.
