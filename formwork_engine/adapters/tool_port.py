"""Shared generator for ported toolbar tools: one entry per tool, no per-tool plumbing.

A tool is a folder of templates plus a ``ToolPort``. Its page loads the web host's shared
assets (theme, fonts, workspace look, bridge, motion, canvas navigation) from the assets
virtual host, so a tool carries only what is its own and a change to the kit reaches every
tool on the next render. See FOUNDATION_SPEC section 8.6.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from formwork_engine import __version__
from formwork_engine.adapters import RenderResult, layout, web_host
from formwork_engine.diagnostics import Diagnostic
from formwork_engine.outputs import binary_file, text_file
from formwork_engine.profile import Profile
from formwork_engine.textutil import PLACEHOLDER, TEMPLATE_DIR, html, kebab, py_string, render, yaml_scalar

IconPainter = Callable[[Profile, bool], bytes]
RESOURCES = Path(__file__).resolve().parents[1] / "resources"


@dataclass(frozen=True)
class Origin:
    """Where a tool that is not MIT came from. Its templates, and everything generated from
    them, are under ``license_id``; the rest of the workspace is not (ADR 0011)."""

    license_id: str
    work: str
    author: str
    url: str
    revision: str
    changes: str

    @property
    def license_text(self) -> str:
        return (RESOURCES / (self.license_id + ".txt")).read_text(encoding="utf-8")

    def notice(self, title: str) -> str:
        return (
            "{title}\n\n"
            "Adapted from {work}, copyright (c) {author}.\n"
            "Original: {url}\n"
            "Revision: {revision}\n"
            "Changes: {changes}\n\n"
            "Every file in this folder is under {license}. The full text is in LICENSE.txt.\n"
            "Using the tool inside your firm puts no conditions on you. If you give it to someone\n"
            "else, give them this folder complete, with LICENSE.txt and this notice, and say what\n"
            "you changed. Other tools in this toolbar are separate and keep their own license.\n"
        ).format(title=title, work=self.work, author=self.author, url=self.url, revision=self.revision,
                 changes=self.changes, license=self.license_id)


@dataclass(frozen=True)
class ToolPort:
    """``files`` maps each generated file name to its template; ``{ns}`` in a name becomes
    the firm's namespace, so two firms' modules never collide in one pyRevit session."""

    surface: str
    title: str
    tooltip: str
    panel: str
    bundle: str
    templates: str
    files: tuple[tuple[str, str], ...]
    icon: IconPainter
    live_gate: str
    origin: Origin | None = None
    bundle_lines: tuple[str, ...] = ()   # more of pyRevit's bundle.yaml, such as "context: zero-doc"
    documents: tuple[str, str] = ("spec.md", "doc.md")      # their templates: two tools can share a folder, and not these

    def button_dir(self, profile: Profile) -> str:
        return "{}/{}.panel/{}.pushbutton".format(layout.tab_dir(profile.config.technical), self.panel, self.bundle)


def template_values(profile: Profile, tool: ToolPort) -> dict[str, str]:
    """Everything a tool template may name; a template uses what it needs."""
    technical, identity = profile.config.technical, profile.config.identity
    tool_host, assets_host = layout.web_host_names(technical)
    return {
        "foundation_version": __version__,
        "author_literal": py_string(identity.author),
        "package": layout.web_host_package(technical),
        "ui_package": layout.ui_kit_package(technical),
        "ns": technical.namespace,
        "tool_id": tool.surface,
        "tool_title": tool.title,
        "title_literal": py_string(tool.title),
        "tool_host": tool_host,
        "assets_host": assets_host,
        "logo_alt": html(identity.logo_alt),
        "brand_name": html(identity.short_name),
        "tagline": html(identity.tagline or ""),
        "support_url": py_string(identity.support_url),
        "help_email": py_string(identity.help_email or ""),
        "suggestions_url": py_string(identity.suggestions_url or ""),
        "tab_id": kebab(technical.tab),
        "tab_display": technical.tab,
        "panel_id": kebab(tool.panel),
        "panel_display": tool.panel,
        "extension_path": layout.extension_dir(technical),
        "tab_path": layout.tab_dir(technical),
        "button_path": tool.button_dir(profile),
        **web_host.shell_values(profile),
    }


def render_template(tool: ToolPort, name: str, values: dict[str, str]) -> str:
    source = (TEMPLATE_DIR / tool.templates / (name + ".tmpl")).read_text(encoding="utf-8")
    used = set(PLACEHOLDER.findall(source))
    return render(source, {key: value for key, value in values.items() if key in used})


def render_tool(profile: Profile, tool: ToolPort) -> RenderResult:
    identity = profile.config.identity
    folder = tool.button_dir(profile)
    values = template_values(profile, tool)
    result = RenderResult()
    for target, template in tool.files:
        name = target.replace("{ns}", profile.config.technical.namespace)
        result.files.append(text_file(folder + "/" + name, render_template(tool, template, values), tool.surface))
    result.files.append(text_file(
        folder + "/bundle.yaml",
        "title: {}\ntooltip: {}\nauthor: {}\nhelp_url: {}\n".format(
            yaml_scalar(tool.title), yaml_scalar(tool.tooltip), yaml_scalar(identity.author), yaml_scalar(identity.support_url))
        + "".join(line + "\n" for line in tool.bundle_lines),
        tool.surface,
    ))
    if tool.origin:
        result.files.append(text_file(folder + "/LICENSE.txt", tool.origin.license_text, tool.surface))
        result.files.append(text_file(folder + "/NOTICE.txt", tool.origin.notice(tool.title), tool.surface))
    for dark in (False, True):
        result.files.append(binary_file(folder + ("/icon.dark.png" if dark else "/icon.png"), tool.icon(profile, dark), tool.surface))
    result.files.append(text_file("docs/toolbar/spec.d/{}.md".format(tool.surface), render_template(tool, tool.documents[0], values), tool.surface))
    result.files.append(text_file("docs/toolbar/tools/{}.md".format(tool.surface), render_template(tool, tool.documents[1], values), tool.surface))
    result.diagnostics.append(Diagnostic(tool.surface + ".live-gate", "info", folder, tool.live_gate))
    return result
