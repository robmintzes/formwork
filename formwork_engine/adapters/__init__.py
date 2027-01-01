"""Platform adapters: pure functions from a Profile to rendered files.

Each adapter returns a RenderResult and never touches the filesystem
(FOUNDATION_SPEC section 6). ``common`` always runs; the rest run when their
surface id is listed in firm.json ``surfaces``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from formwork_engine.diagnostics import Diagnostic
from formwork_engine.outputs import OutputFile
from formwork_engine.profile import Profile


@dataclass
class RenderResult:
    files: list[OutputFile] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)


Adapter = Callable[[Profile], RenderResult]


def _registry() -> dict[str, Adapter]:
    from formwork_engine.adapters import (
        common,
        align_boxes,
        array_along_path,
        auto_tag,
        bim_help,
        copy_filters,
        copy_scope_boxes,
        crop_adjust,
        curve_boolean,
        governance,
        html_guide,
        grid_bubbles,
        inplace_to_loadable,
        legend_labels,
        level_tools,
        material_legend,
        materials_batch,
        own_grids,
        mcp_bridge,
        pattern_studio,
        pyrevit_sample,
        python_app,
        reload_pyrevit,
        renumber_along_path,
        replace_element,
        revit_addin,
        segment_slicer,
        selection_3d,
        sheet_export,
        tag_doctor,
        spline_to_arcs,
        spot_elevation,
        type_mark_sync,
        ui_kit,
        views_3d,
        web_host,
        web_app,
        wpf_specimen,
    )

    return {
        "common": common.render,
        "pyrevit-sample": pyrevit_sample.render,
        "wpf-specimen": wpf_specimen.render,
        "html-guide": html_guide.render,
        "governance": governance.render,
        "mcp-bridge": mcp_bridge.render,
        "ui-kit": ui_kit.render,
        "web-host": web_host.render,
        "array-along-path": array_along_path.render,
        "spline-to-arcs": spline_to_arcs.render,
        "segment-slicer": segment_slicer.render,
        "curve-boolean": curve_boolean.render,
        "inplace-to-loadable": inplace_to_loadable.render,
        "replace-element": replace_element.render,
        "copy-filters": copy_filters.render,
        "renumber-along-path": renumber_along_path.render,
        "grid-bubbles": grid_bubbles.render,
        "crop-adjust": crop_adjust.render,
        "copy-scope-boxes": copy_scope_boxes.render,
        "align-scope-box": align_boxes.render_scope_box,
        "align-section-box": align_boxes.render_section_box,
        "level-pair": level_tools.render_pair,
        "add-finish-levels": level_tools.render_finish,
        "add-slab-levels": level_tools.render_slab,
        "own-grids-levels": own_grids.render,
        "3d-by-workset": views_3d.render_workset,
        "3d-by-scope-box": views_3d.render_scope_box,
        "material-legend": material_legend.render,
        "legend-labels": legend_labels.render,
        "type-mark-sync": type_mark_sync.render,
        "materials-batch": materials_batch.render,
        "auto-tag": auto_tag.render,
        "tag-doctor": tag_doctor.render,
        "custom-spot-elevation": spot_elevation.render,
        "pattern-studio": pattern_studio.render,
        "sheet-export": sheet_export.render,
        "3d-by-selection": selection_3d.render,
        "bim-help": bim_help.render,
        "reload-pyrevit": reload_pyrevit.render,
        "revit-addin": revit_addin.render,
        "python-app": python_app.render,
        "web-app": web_app.render,
    }


def known_adapters() -> frozenset[str]:
    """Adapter ids a manifest may legitimately name."""
    return frozenset(_registry())


def render_all(profile: Profile) -> RenderResult:
    """Run ``common`` plus every enabled surface adapter, in a fixed order."""
    registry = _registry()
    combined = RenderResult()
    for adapter_id in ("common",) + tuple(s for s in registry if s in profile.config.surfaces):
        result = registry[adapter_id](profile)
        combined.files.extend(result.files)
        combined.diagnostics.extend(result.diagnostics)
    return combined
