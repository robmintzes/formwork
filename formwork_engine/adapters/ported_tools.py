"""Every ported toolbar tool, in ribbon order. Notices, previews and tests read this list."""

from __future__ import annotations

from formwork_engine.adapters import (
    array_along_path, copy_filters, copy_scope_boxes, crop_adjust, grid_bubbles, inplace_to_loadable, pattern_studio, reload_pyrevit, renumber_along_path,
    segment_slicer, spline_to_arcs)
from formwork_engine.adapters.tool_port import ToolPort

TOOLS: tuple[ToolPort, ...] = (
    array_along_path.TOOL, spline_to_arcs.TOOL, segment_slicer.TOOL, inplace_to_loadable.TOOL, copy_filters.TOOL, renumber_along_path.TOOL, grid_bubbles.TOOL,
    crop_adjust.TOOL, copy_scope_boxes.TOOL, pattern_studio.TOOL, reload_pyrevit.TOOL)
