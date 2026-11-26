"""Rows of a data table with object references that keep their import index. uasset_props gives a reference as text
(import:HandNailsNew (SkeletalMesh)); two imports of the same name in different packages give the same text. Read here
again from the table package, each reference is a Ref: the same text, plus the index it was read from.

A row the table does not write in full keeps the defaults of its row struct for what is missing: the game's DataTable
makes each row with UUserDefinedStruct::InitializeStruct (a copy of the struct's DefaultStructInstance) and reads the
row's tagged properties over it. struct_defaults reads that default instance from the cooked UserDefinedStruct."""
import struct
import tkaread.converters  # noqa: F401
from uasset_props import clsname, read_summary_bytes
from tkaread.formats.props import Reader


class Ref(str):
    """Reference text as uasset_props prints it, plus the raw object index (< 0 import, > 0 export)."""
    import_index = 0

    def __new__(cls, text, import_index):
        r = str.__new__(cls, text)
        r.import_index = import_index
        return r


class IndexReader(Reader):
    def objref(self):
        start = self.p
        text = super().objref()
        i = struct.unpack_from("<i", self.d, start)[0]
        return Ref(text, i) if text is not None else None


class Rows(dict):
    """{row name: props} with misread: the rows in which the guarded reader refused a runaway count (formats.props;
    the row's other values read on)."""
    misread = frozenset()


# what a broken or foreign table package raises while being decoded
ERRORS = (ValueError, IndexError, KeyError, struct.error, UnicodeDecodeError)


def table_rows(ua, ue):
    """{row name: props} of the first DataTable export of a package, references as Ref; None if it has no table."""
    d, names, imps, exps, _total = read_summary_bytes(ua)
    data = d + ue
    for (on, cls, sup, outer, ssz, soff) in exps:
        if clsname(cls, imps, exps) not in ("DataTable", "CompositeDataTable") or ssz == 0:
            continue
        r = IndexReader(data, names, imps, exps)
        r.p = soff
        r.props()
        r.i32()                                           # bHasGuid flag (UObject::Serialize)
        rows, bad = Rows(), set()
        for _i in range(r.i32()):
            rn = r.fname()
            before = len(r.misread)
            rows[rn] = r.props()
            if len(r.misread) > before:
                bad.add(rn)
        rows.misread = frozenset(bad)
        return rows
    return None


def row_struct(ua, ue):
    """The RowStruct reference (Ref) of the first DataTable export of a package; None if it has none."""
    d, names, imps, exps, _total = read_summary_bytes(ua)
    data = d + ue
    for (on, cls, sup, outer, ssz, soff) in exps:
        if clsname(cls, imps, exps) not in ("DataTable", "CompositeDataTable") or ssz == 0:
            continue
        r = IndexReader(data, names, imps, exps)
        r.p = soff
        return r.props().get("RowStruct")
    return None


# FProperty types (UE 4.27, cooked) and what each serializes after the common FProperty fields
_REF = ("ObjectProperty", "WeakObjectProperty", "LazyObjectProperty", "SoftObjectProperty", "InterfaceProperty",
        "StructProperty", "ByteProperty", "DelegateProperty", "MulticastDelegateProperty", "MulticastInlineDelegateProperty",
        "MulticastSparseDelegateProperty")                                  # one object index
_TWO_REFS = ("ClassProperty", "SoftClassProperty")                         # property class + meta class
_NESTED = {"ArrayProperty": 1, "SetProperty": 1, "MapProperty": 2, "EnumProperty": 1}   # inner properties (Enum: + index)
_PLAIN = ("IntProperty", "Int8Property", "Int16Property", "Int64Property", "UInt16Property", "UInt32Property",
          "UInt64Property", "FloatProperty", "DoubleProperty", "NameProperty", "StrProperty", "TextProperty")


def _skip_property(r):
    """Reads one serialized FProperty (FName type first) as UE 4.27 cooks it: FField name and flags; ArrayDim, ElementSize,
    PropertyFlags (u64), RepIndex (u16), RepNotifyFunc (FName), BlueprintReplicationCondition (u8); then the type's own."""
    typ = r.fname()
    r.fname(); r.u32()
    r.i32(); r.i32(); r.p += 8 + 2
    r.fname(); r.u8()
    if typ == "BoolProperty":
        r.p += 6                                             # FieldSize, ByteOffset, ByteMask, FieldMask, NativeBool, Value
    elif typ in _REF:
        r.i32()
    elif typ in _TWO_REFS:
        r.i32(); r.i32()
    elif typ in _NESTED:
        if typ == "EnumProperty":
            r.i32()
        for _i in range(_NESTED[typ]):
            _skip_property(r)
    elif typ not in _PLAIN:
        raise ValueError("property type %s" % typ)


def struct_defaults(ua, ue):
    """{member: value} of the default instance of the first UserDefinedStruct export (tagged properties, member names
    as cooked: Name_<n>_<guid>); None if the package has none. UStruct as UE 4.27 cooks it: the object's tagged
    properties and GUID flag, SuperStruct, Children, the FProperty list, the script (bytecode and storage size, storage),
    StructFlags (u32), then the default instance."""
    d, names, imps, exps, _total = read_summary_bytes(ua)
    data = d + ue
    for (on, cls, sup, outer, ssz, soff) in exps:
        if clsname(cls, imps, exps) != "UserDefinedStruct" or ssz == 0:
            continue
        r = IndexReader(data, names, imps, exps)
        r.p = soff
        r.props()
        r.i32()                                           # bHasGuid flag (UObject::Serialize)
        r.i32()                                           # SuperStruct
        n = r.i32()                                       # Children
        r.p += 4 * n
        for _i in range(r.i32()):
            _skip_property(r)
        r.i32()                                           # script bytecode size
        n = r.i32()                                       # script storage
        r.p += n
        r.u32()                                           # StructFlags
        out = r.props()
        if r.p != soff + ssz:
            raise ValueError("struct defaults end at %d, the export at %d" % (r.p - soff, ssz))
        return out
    return None
