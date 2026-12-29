"""The browser preview of 3D by Scope Box. See views_3d.py."""

from tests.support import views_3d


class PreviewHost(views_3d.PreviewHost):
    tool = views_3d.SCOPE_BOX
