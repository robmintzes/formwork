"""Every ported toolbar tool, in ribbon order. Notices, previews and tests read this list."""

from __future__ import annotations

from formwork_engine.adapters import (
    align_boxes, array_along_path, auto_tag, bim_help, copy_filters, copy_scope_boxes, crop_adjust, curve_boolean, grid_bubbles, inplace_to_loadable, legend_labels, level_tools, material_legend, materials_batch, own_grids,
    pattern_studio, reload_pyrevit, renumber_along_path, replace_element, segment_slicer, selection_3d, sheet_export, spline_to_arcs, spot_elevation, tag_doctor, type_mark_sync, views_3d)
from formwork_engine.adapters.tool_port import ToolPort

TOOLS: tuple[ToolPort, ...] = (
    array_along_path.TOOL, spline_to_arcs.TOOL, segment_slicer.TOOL, curve_boolean.TOOL, inplace_to_loadable.TOOL, replace_element.TOOL, copy_filters.TOOL, renumber_along_path.TOOL, grid_bubbles.TOOL,
    crop_adjust.TOOL, copy_scope_boxes.TOOL, align_boxes.SCOPE_BOX, align_boxes.SECTION_BOX, level_tools.LEVEL_PAIR, level_tools.ADD_FINISH, level_tools.ADD_SLAB, own_grids.TOOL, selection_3d.TOOL, views_3d.WORKSET, views_3d.SCOPE_BOX, material_legend.TOOL, type_mark_sync.TOOL, materials_batch.TOOL, auto_tag.TOOL, tag_doctor.TOOL, spot_elevation.TOOL,
    legend_labels.TOOL, pattern_studio.TOOL, sheet_export.TOOL, bim_help.TOOL, reload_pyrevit.TOOL)
