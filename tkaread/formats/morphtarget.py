"""MorphTarget exports of a cooked mesh package (UE 4.27), LOD 0 only. Layout checked on all 21
MorphTarget exports of Jodi's mesh Female:

    tagged properties | bGuid i32 | StripFlags u8[2] | NumLODs i32
    LOD: n i32, n x FMorphTargetDelta {f32 PositionDelta[3], f32 TangentZDelta[3], u32 SourceIdx} (28 bytes),
         NumBaseMeshVerts i32, SectionIndices i32 n + i32[n], bGeneratedByEngine i32
SourceIdx counts in the LOD 0 vertex buffer."""
import struct
from dataclasses import dataclass
import tkaread.converters  # noqa: F401
from tkaread.formats.props import Reader

READER_VERSION = 1
RECORD = 28


class MorphError(Exception):
    pass


@dataclass
class Morph:
    name: str
    count: int
    deltas: bytes


def _class(pkg, ex):
    return pkg.imports[-ex.class_index - 1].object_name if ex.class_index < 0 else None


def read_package(pkg):
    """[Morph] of every MorphTarget export of a read package; MorphError on malformed data."""
    try:
        return [_read(pkg, ex) for ex in pkg.exports if _class(pkg, ex) == "MorphTarget"]
    except (struct.error, IndexError, KeyError, ValueError) as e:
        raise MorphError("malformed morph target: %s" % e) from e


def _read(pkg, ex):
    d = ex.data
    r = Reader(d, pkg.names, pkg.imports, pkg.exports)
    while True:
        t = r.tag()
        if t is None:
            break
        if t["size"] < 0:
            raise MorphError("negative property size")
        r.p += t["size"]
    p = r.p + 4 + 2                                          # bGuid, strip flags
    nlods, = struct.unpack_from("<i", d, p); p += 4
    if nlods < 1:
        return Morph(ex.object_name, 0, b"")
    n, = struct.unpack_from("<i", d, p); p += 4
    if n < 0 or p + RECORD * n + 8 > len(d):
        raise MorphError("%s: %d deltas beyond the export" % (ex.object_name, n))
    deltas = bytes(d[p:p + RECORD * n]); p += RECORD * n
    _nbase, k = struct.unpack_from("<ii", d, p); p += 8
    if k < 0 or p + 4 * k + 4 > len(d):
        raise MorphError("%s: section list beyond the export" % ex.object_name)
    return Morph(ex.object_name, n, deltas)
