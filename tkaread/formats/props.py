"""Tagged properties of cooked packages through the converters' reader (uasset_props, unchanged) with one guard: an array
or map whose count its bytes cannot hold is not walked. A struct the package serialised natively while the generic
reader takes it for tagged properties (a Material's editor inputs - Metallic, Specular, Normal, EmissiveColor - in a mod
cooked with editor data; the "Ankle" mod's Bottom1) reads as an ArrayProperty with a count of hundreds of millions:
uasset_props walks every element, each read failing in place (45 s and a list of millions of error strings for one 59 KB
material). Here such a count fails at once: the value is an error like any value the reader cannot read, the reader goes
on after the tag (its size), so every property it reads right reads the same (all 1257 materials of a test installation's
clothes mods: identical), and the misread is recorded (Reader.misread; dump_bytes' entry "misread") so the callers can
report it. Every reader of tagged properties outside converters/ goes through this module."""
import re
import tkaread.converters  # noqa: F401  (puts the converters on sys.path)
import uasset_props
from uasset_props import clsname, read_summary_bytes


class Reader(uasset_props.Reader):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.misread = []                    # what the guard refused: "count n does not fit into m bytes at offset p"

    def _count(self, n, size, least):
        """n elements of at least `least` bytes each (a byte or bool is the smallest array element, a map pair has two)
        must fit into the tag's size (0: an element's own, unknown) and into what is left of the data."""
        room = len(self.d) - self.p
        if size:
            room = min(room, size)
        if n < 0 or n * least > room:
            msg = "count %d does not fit into %d bytes at offset %d" % (n, room, self.p)
            self.misread.append(msg)
            raise ValueError(msg)

    def array_value(self, inner, size, is_set=False):
        start = self.p
        if is_set:
            self.i32()
        n = self.i32()
        self._count(n, size - (self.p - start) if size else 0, 1)
        self.p = start
        return super().array_value(inner, size, is_set)

    def map_value(self, kt, vt, size):
        start = self.p
        self.i32()
        n = self.i32()
        self._count(n, size - 8 if size else 0, 2)
        self.p = start
        return super().map_value(kt, vt, size)


def read_props(data, names, imps, exps, error, at=0):
    """(tagged properties of the export data from offset at, the Reader after them); a misread raises error (the format
    reader's own exception) with the guard's message."""
    r = Reader(data, names, imps, exps)
    r.p = at
    got = r.props()
    if r.misread:
        raise error("properties misread: %s" % "; ".join(r.misread[:3]))
    return got, r


def dump_bytes(ua, ue, export_filter=None):
    """{export name: {"class", "props"[, "rows"][, "misread"]} or {"class", "error", "at"}} of a package in memory, as
    uasset_props.dump_bytes gives it (the same walk, DataTable rows included), read through the guarded Reader; "misread":
    the counts the guard refused in that export."""
    d, names, imps, exps, _total = read_summary_bytes(ua)
    data = d + ue
    result = {}
    for (on, cls, _sup, _outer, ssz, soff) in exps:
        cn = clsname(cls, imps, exps)
        if export_filter and not re.search(export_filter, on):
            continue
        if cn in ("Function", "K2Node_Event") or ssz == 0:
            continue
        r = Reader(data, names, imps, exps)
        r.p = soff
        try:
            entry = {"class": cn, "props": r.props()}
            if cn in ("DataTable", "CompositeDataTable"):
                rows = {}
                r.i32()                                    # bHasGuid flag (UObject::Serialize)
                for _i in range(r.i32()):
                    rn = r.fname()
                    rows[rn] = r.props()
                entry["rows"] = rows
            if r.misread:
                entry["misread"] = list(r.misread)
            result[on] = entry
        except Exception as e:
            result[on] = {"class": cn, "error": str(e), "at": r.p - soff}
    return result
