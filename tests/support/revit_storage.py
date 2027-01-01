"""A stand-in for Extensible Storage, and for a project that has hidden records in it."""

from __future__ import annotations

import types


class Schema:
    registered: dict[str, "Schema"] = {}

    @staticmethod
    def Lookup(guid):
        return Schema.registered.get(guid)

    def GetField(self, name):
        return name if name in self.fields else None


class SchemaBuilder:
    def __init__(self, guid):
        self.made = Schema()
        self.made.guid, self.made.fields = guid, []

    def SetSchemaName(self, name):
        self.made.name = name

    def SetReadAccessLevel(self, level):
        assert level == "Public"

    SetWriteAccessLevel = SetReadAccessLevel

    def AddSimpleField(self, name, kind):
        assert kind is str
        self.made.fields.append(name)

    def Finish(self):
        assert self.made.guid not in Schema.registered, "Revit refuses a second schema with the same id"
        Schema.registered[self.made.guid] = self.made
        return self.made


class _Typed:
    """What has to be told the type of a value first, as .NET's generic methods: entity.Get[String]("text")."""

    def __init__(self, work):
        self.work = work

    def __getitem__(self, kind):
        assert kind is str
        return self.work


class Entity:
    def __init__(self, schema=None):
        self.schema, self.values = schema, {}
        self.Get, self.Set = _Typed(self._get), _Typed(self._set)

    def _get(self, name):
        assert name in self.schema.fields, "Revit raises for a field that a schema doesn't have"
        return self.values.get(name, "")

    def _set(self, name, value):
        assert name in self.schema.fields and isinstance(value, str)
        self.values[name] = value

    def IsValid(self):
        return self.schema is not None


class DataStorage:
    def __init__(self, doc):
        self.Id, self.UniqueId, self.entities = len(doc.stored) + 1, "stored-{:03}".format(len(doc.stored) + 1), {}

    @staticmethod
    def Create(doc):
        assert doc.changing, "outside a transaction"
        doc.stored.append(DataStorage(doc))
        return doc.stored[-1]

    def GetEntity(self, schema):
        assert schema is not None
        return self.entities.get(schema.guid, Entity())

    def SetEntity(self, entity):
        self.entities = dict(self.entities, **{entity.schema.guid: entity})


class Document:
    """``held`` is {id of an element: who has it}, and ``newer`` the ids that somebody has changed in the central model. ``refuses`` has Revit take a commit back."""

    IsDetached = False
    unseen = ()             # ids of ``held`` that this copy of the project doesn't know of yet

    def __init__(self, workshared=False):
        self.stored, self.IsWorkshared, self.held, self.newer, self.refuses, self.changing, self.steps = [], workshared, {}, set(), False, 0, []


class _Change:
    """A transaction, or a group of them. Taking it back brings the records back as they were."""

    def __init__(self, doc, name):
        self.doc, self.name, self.state = doc, name, None

    def Start(self):
        self.before, self.state = [(each, dict(each.entities)) for each in self.doc.stored], "Started"
        self.doc.changing += isinstance(self, Transaction)
        return "Started"

    def _end(self, state):
        self.doc.changing -= isinstance(self, Transaction)
        self.state = state
        return state

    def RollBack(self):
        self.doc.stored[:] = [each for each, _ in self.before]
        for each, entities in self.before:
            each.entities = entities
        return self._end("RolledBack")

    def HasStarted(self):
        return self.state is not None

    def HasEnded(self):
        return self.state in ("Committed", "RolledBack")

    def Dispose(self):
        pass


class Transaction(_Change):
    def Commit(self):
        return self.RollBack() if self.doc.refuses else self._end("Committed")

    def GetFailureHandlingOptions(self):
        return types.SimpleNamespace(SetFailuresPreprocessor=lambda each: None, SetForcedModalHandling=lambda each: None, SetClearAfterRollback=lambda each: None)

    def SetFailureHandlingOptions(self, options):
        pass


class TransactionGroup(_Change):
    """A step in Undo. One inside another is a part of it."""
    IsFailureHandlingForcedModal = False

    def Start(self):
        self.first = len(self.doc.steps)
        return super().Start()

    def RollBack(self):
        del self.doc.steps[self.first:]
        return super().RollBack()

    def Assimilate(self):
        self.doc.steps[self.first:] = [self.name]
        return self._end("Committed")


def _shared(doc):
    assert doc.IsWorkshared and not doc.IsDetached, "only a project with a central model knows who has what"
    return doc


def modules():
    """{name: module} for sys.modules: what the kit's changes.py and standards.py use of Revit and .NET."""
    def module(name, **values):
        made = types.ModuleType(name)
        made.__dict__.update(values)
        return made

    def plain(*names):
        return types.SimpleNamespace(**{name: name for name in names})
    Schema.registered = {}
    storage = module("Autodesk.Revit.DB.ExtensibleStorage", Schema=Schema, SchemaBuilder=SchemaBuilder, Entity=Entity, DataStorage=DataStorage, AccessLevel=plain("Public"))
    db = module("pyrevit.DB", TransactionStatus=plain("Started", "Committed", "RolledBack"), Transaction=Transaction, TransactionGroup=TransactionGroup, IFailuresPreprocessor=object,
                FilteredElementCollector=lambda doc: types.SimpleNamespace(OfClass=lambda kind: list(doc.stored)), CheckoutStatus=plain("OwnedByOtherUser", "NotOwned"),
                ModelUpdatesStatus=plain("UpdatedInCentral", "DeletedInCentral", "CurrentWithCentral"), WorksharingUtils=types.SimpleNamespace(
                    GetCheckoutStatus=lambda doc, key: "OwnedByOtherUser" if key in _shared(doc).held and key not in doc.unseen else "NotOwned", GetWorksharingTooltipInfo=lambda doc, key: types.SimpleNamespace(Owner=doc.held[key]),
                    GetModelUpdatesStatus=lambda doc, key: "UpdatedInCentral" if key in _shared(doc).newer else "CurrentWithCentral"))
    kinds = ("ArgumentException", "InvalidOperationException", "CorruptModelException", "ModificationForbiddenException", "ModificationOutsideTransactionException", "RegenerationFailedException")
    errors = module("Autodesk.Revit.Exceptions", **{name: type(name, (Exception,), {}) for name in kinds})
    revit_db = module("Autodesk.Revit.DB", ExtensibleStorage=storage)
    revit = module("Autodesk.Revit", DB=revit_db, Exceptions=errors)
    return {"Autodesk": module("Autodesk", Revit=revit), "Autodesk.Revit": revit, "Autodesk.Revit.DB": revit_db, "Autodesk.Revit.DB.ExtensibleStorage": storage, "Autodesk.Revit.Exceptions": errors,
            "pyrevit": module("pyrevit", DB=db), "pyrevit.DB": db, "System": module("System", Guid=str, String=str)}
