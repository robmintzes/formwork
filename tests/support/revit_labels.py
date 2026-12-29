# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that Legend Labels uses: a legend view with legend components, the types they show, and text
notes. Text notes, text types and Extensible Storage are Material Legend's, in revit_legends.py.

It is not evidence about Revit. What it does the same is what Autodesk documents: a note's place is its top corner on the side
that it is aligned to, its height is on the sheet and only known after Regenerate, and what is stored in an element is copied along
with it. What nobody has measured can be switched: with ``bottom_corner`` the place of a note that is aligned to its bottom is its
bottom corner, and with ``pins_hold`` a pinned note can't be moved.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
try:
    from tests.support import revit_grids, revit_legends
except ImportError:         # on IronPython, with this folder on the path
    import revit_grids
    import revit_legends

plain, ElementId, XYZ, NONE = revit_legends.plain, revit_legends.ElementId, revit_legends.XYZ, revit_legends.NONE
Refusal, BadArgument, named = revit_legends.Refusal, revit_legends.BadArgument, revit_legends.named
LINE = 1.5                  # how high a line is, for the size of its letters


class Document(revit_legends.Document):
    """``stuck`` are the ids of notes that Revit won't change. ``painted`` counts how often the view was painted again."""

    def __init__(self, title="Harbor Library"):
        revit_legends.Document.__init__(self, title)
        self.bottom_corner, self.pins_hold, self.stuck, self.painted = False, True, set(), 0

    def Delete(self, which):
        for key in [which] if isinstance(which, ElementId) else which:
            if key.Value in self.stuck:
                raise BadArgument("ElementId cannot be deleted.")
        return revit_legends.revit_curves.Document.Delete(self, which)


class TextNoteType(revit_legends.TextNoteType):
    def __init__(self, doc, name, inches):
        revit_legends.TextNoteType.__init__(self, doc, name)
        self.size = inches / 12.0

    def get_Parameter(self, which):
        return plain(AsDouble=staticmethod(lambda: self.size)) if which == "TEXT_SIZE" else None


class TextNote(revit_legends.TextNote):
    """``bold`` is what somebody has made bold in it. That is lost when the text is set."""
    bold, LeaderCount = "", 0

    @staticmethod
    def Create(doc, view, point, text, options):
        doc.must_be_open()
        if not isinstance(doc.GetElement(options.kind), TextNoteType) or not text:
            raise BadArgument("The options structure does not contain a valid text type.")
        made = TextNote(doc, view, point, doc.notes_come_out or text, options.kind)
        made.__dict__["_VerticalAlignment"], made.__dict__["_HorizontalAlignment"] = options.VerticalAlignment, options.HorizontalAlignment
        return made

    def _change(self):
        self.Document.must_be_open()
        if self.Id.Value in self.Document.stuck:
            raise Refusal("The text note can't be changed.")

    def _aligned(name):
        def write(self, value):
            if self.__dict__.get("_" + name) is not None:           # not while it is being made
                self._change()
            self.__dict__["_" + name] = value
        return property(lambda self: self.__dict__["_" + name], write)
    HorizontalAlignment, VerticalAlignment = _aligned("HorizontalAlignment"), _aligned("VerticalAlignment")

    def GetTypeId(self):
        return self.kind

    def ChangeTypeId(self, key):
        self._change()
        self.kind, self.measured = key, False

    @property
    def Height(self):
        kind = self.Document.GetElement(self.kind)
        return LINE * kind.size * len(self._text.replace("\n", "\r").split("\r")) if self.measured and kind is not None else 0.0

    @property
    def Text(self):
        return self._text.replace("\n", "\r") + "\r"

    @Text.setter
    def Text(self, value):
        self._change()
        if not value:
            raise BadArgument("The text is empty.")
        self._text, self.measured, self.bold = self.Document.notes_come_out or value, False, ""

    def _down(self):
        """How far the corner that ``Coord`` is about is under the top."""
        if not (self.Document.bottom_corner and self.VerticalAlignment == "Bottom"):
            return 0.0
        height = LINE * self.Document.GetElement(self.kind).size * len(self._text.replace("\n", "\r").split("\r"))
        return height * self.Document.GetElement(self.OwnerViewId).Scale

    @property
    def Coord(self):
        return self._coord - XYZ(0, self._down())

    @Coord.setter
    def Coord(self, value):
        self._change()
        if self.Pinned and self.Document.pins_hold:
            raise Refusal("A pinned element can't be moved.")
        self._coord = value + XYZ(0, self._down())

    def drag(self, right, up):
        """Somebody moves it in Revit."""
        self._coord = self._coord + XYZ(right, up)

    def lines(self):
        return self._text.replace("\n", "\r").split("\r")


def text_options(kind):
    return type("TextNoteOptions", (object,), {"kind": kind, "HorizontalAlignment": "Left", "VerticalAlignment": "Top"})()


class FamilyType(revit_legends.ElementType):
    """A door type and the like. ``says`` is [(name, value)]: a text, None without a value, or (what Revit shows,) for a number, which
    says "0.00" without one. An id is one of another element."""

    def __init__(self, doc, family, name, says):
        revit_legends.ElementType.__init__(self, doc, "{0} : {1}".format(family, name))
        self.says, self.broken = list(says), ()

    @property
    def Parameters(self):
        return [self._parameter(name, value) for name, value in self.says]

    def _parameter(self, name, value):
        if name in self.broken:
            return plain(Definition=plain(Name=name))           # everything else about it fails
        if isinstance(value, ElementId):
            there = self.Document.GetElement(value)
            return plain(Definition=plain(Name=name), HasValue=True, StorageType="ElementId", AsElementId=staticmethod(lambda: value),
                         AsValueString=staticmethod(lambda: there._name if there else "<None>" if value == NONE else None))
        number = isinstance(value, tuple)
        return plain(Definition=plain(Name=name), HasValue=value is not None and value != (None,), StorageType="Double" if number else "String",
                     AsString=staticmethod(lambda: None if number else value), AsValueString=staticmethod(lambda: (value[0] or "0.00") if number else value))

    def say(self, name, value):
        self.says = [(each, value if each == name else was) for each, was in self.says]


class LegendComponent(revit_legends.Element):
    """``box`` is (left, bottom, right, top) in the view, in feet. ``is_hidden`` when somebody has hidden it there."""
    is_hidden = False

    def __init__(self, doc, view, kind, box, side="Front"):
        revit_legends.Element.__init__(self, doc, "Legend component", "OST_LegendComponents")
        self.OwnerViewId, self.kind, self.box, self.side = view.Id, kind, box, side

    def get_Parameter(self, which):
        kind = self.kind
        if which == "LEGEND_COMPONENT":
            return plain(AsElementId=staticmethod(lambda: NONE if kind is None else kind.Id), AsValueString=staticmethod(lambda: "" if kind is None else kind._name))
        return plain(AsValueString=staticmethod(lambda: self.side)) if which == "LEGEND_COMPONENT_VIEW" else None

    def get_BoundingBox(self, view):
        if self.box is None:
            return None
        return plain(Min=XYZ(self.box[0], self.box[1], 0), Max=XYZ(self.box[2], self.box[3], 0))

    def drag(self, right, up):
        self.box = self.box[0] + right, self.box[1] + up, self.box[2] + right, self.box[3] + up


class Legend(revit_legends.View):
    def __init__(self, doc, name, scale=48):
        revit_legends.View.__init__(self, doc, name, "Legend", scale)

    @property
    def shows(self):
        return [element for element in self.Document.all() if getattr(element, "OwnerViewId", None) == self.Id and not getattr(element, "is_hidden", False)]

    @shows.setter
    def shows(self, value):
        pass


def copy_of(element, view, right=0.0, up=0.0):
    """What Revit makes when somebody copies a component or a note: another element that keeps what is stored in it."""
    doc = element.Document
    if isinstance(element, LegendComponent):
        made = LegendComponent(doc, view, element.kind, element.box, element.side)
    else:
        made = TextNote(doc, view.Id, element._coord, element._text, element.kind)
        for name in ("HorizontalAlignment", "VerticalAlignment"):
            made.__dict__["_" + name] = getattr(element, name)
        made.stored, made.measured = dict(element.stored), True
    made.drag(right, up)
    return made


def duplicate(view, name):
    """Duplicate with Detailing."""
    made = Legend(view.Document, name, view.Scale)
    for element in list(view.shows):
        copy_of(element, made)
    return made


def modules(doc, alerts=None):
    found = revit_legends.modules(doc, alerts)
    db = found["Autodesk.Revit.DB"]
    for kind in (TextNote, TextNoteType):
        setattr(db, kind.__name__, kind)
    db.SubTransaction = revit_grids.SubTransaction
    db.ElementType, db.TextNoteOptions, db.StorageType = revit_legends.ElementType, text_options, plain(String="String", Double="Double", ElementId="ElementId")
    db.ViewType = plain(Legend="Legend", FloorPlan="FloorPlan", DraftingView="DraftingView")
    db.HorizontalTextAlignment, db.VerticalTextAlignment = plain(Left="Left", Center="Center", Right="Right"), plain(Top="Top", Middle="Middle", Bottom="Bottom")
    system = found["System"]
    system.DateTime = plain(UtcNow=plain(ToString=staticmethod(lambda how, clock=[0]: clock.__setitem__(0, clock[0] + 1) or "2026-12-29T10:00:{0:02d}".format(clock[0]))))
    return found


def project():
    """A legend of doors and a window at 1/4", in two rows. The first door is there from the front and from above."""
    doc = Document()
    TextNoteType(doc, "1/8\" Arial Bold", 0.125)
    doc.default_text = TextNoteType(doc, "3/32\" Arial", 0.09375)
    TextNoteType(doc, "1/16\" Arial", 0.0625)

    def door(family, name, mark, width, height, rating, about):
        return FamilyType(doc, family, name, [("Type Mark", mark), ("Width", (width,)), ("Height", (height,)), ("Fire Rating", rating), ("Description", about),
                                              ("Manufacturer", None), ("Cost", (None,)), ("Type Comments", "Closer by others\r\nCard reader" if mark == "D2" else "")])
    single = door("Single Flush", "36\" x 84\"", "D1", "3'-0\"", "7'-0\"", "", "Painted, flush")
    glass = door("Single Glass", "36\" x 96\"", "D2", "3'-0\"", "8'-0\"", "45 min", "Narrow stile")
    double = door("Double Flush", "72\" x 84\"", "D3", "6'-0\"", "7'-0\"", "90 min", u"Tür, zweiflügelig")
    window = FamilyType(doc, "Fixed", "48\" x 60\"", [("Type Mark", "W1"), ("Width", ("4'-0\"",)), ("Height", ("5'-0\"",)), ("Description", "")])
    doc.legend = Legend(doc, "Door types")
    doc.parts = [LegendComponent(doc, doc.legend, double, (20, 20, 26, 27)), LegendComponent(doc, doc.legend, single, (0, 20, 3, 27)),
                 LegendComponent(doc, doc.legend, window, (10, 2, 14, 7)), LegendComponent(doc, doc.legend, glass, (10, 20, 13, 28)),
                 LegendComponent(doc, doc.legend, single, (0, 3, 3, 6), "Floor Plan")]
    doc.empty = Legend(doc, "Symbols")
    doc.plan = revit_legends.View(doc, "Level 1")
    doc.note = TextNote(doc, doc.legend.Id, XYZ(0, 35), "DOOR TYPES", doc.default_text.Id)       # somebody's own
    doc.note.__dict__.update(_VerticalAlignment="Top", _HorizontalAlignment="Left")
    doc.ActiveView = doc.legend
    return doc
