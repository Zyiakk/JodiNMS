"""A cooked USkeletalMesh (UE 4.27) read for drawing: material slots, reference skeleton, and LOD 0's sections, index
buffer, positions, tangent basis, UVs and skin weights as the cook stored them. Further LODs are not read. Layout
checked on real clothes:

    tagged properties | bGuid i32 | StripFlags 2 | bounds 7 f32 | Materials: n, n × (objref i32, FName,
    bSerializeImportedMaterialSlotName i32 = 0, UVChannelInfo 24)
    | RefSkeleton: bones n × (FName, parent i32), poses n × 10 f32, name map n × (FName, i32) | bCooked i32 | LODs n i32
    LOD: StripFlags 2, bCookedOut i32, bInlined i32, RequiredBones u16[], sections, ActiveBoneIndices u16[], BuffersSize u32,
         StripFlags 2, indices (size u8, bulk), positions (stride u32, n u32, bulk), StaticMeshVertexBuffer (StripFlags 2,
         NumTexCoords u32, n u32, FullPrecisionUVs i32, HighPrecisionTangents i32, tangent bulk (one element per
         vertex), UV bulk (one element per vertex and channel)), FSkinWeightVertexBuffer (StripFlags 2,
         bVariableBonesPerVertex i32, MaxBoneInfluences i32, NumBones i32, NumVertices i32, bUse16BitBoneIndex i32,
         bulk of bytes: per vertex MaxBoneInfluences u8 bone indices, then as many u8 weights), …
    section: …, BoneMap u16[] (a vertex's bone index counts in its section's BoneMap, which names RefSkeleton bones), …
    bulk = element size i32, count i32, data"""
import struct
from dataclasses import dataclass, field
import tkaread.converters  # noqa: F401
from uasset_pkg import Package
from tkaread.formats.props import Reader

READER_VERSION = 3            # 2: skin weights and bone maps; 3: slot and bone names with their FName number


class MeshError(Exception):
    pass


class NotAMesh(MeshError):
    """The package has no SkeletalMesh at all (an animation blueprint that only names the class)."""


@dataclass
class Section:
    material: int
    first_index: int
    triangles: int
    base_vertex: int
    vertices: int
    disabled: bool
    bone_map: list = field(default_factory=list)      # section bone index -> RefSkeleton bone


@dataclass
class Mesh:
    materials: list = field(default_factory=list)
    slot_names: list = field(default_factory=list)
    bones: list = field(default_factory=list)
    poses: list = field(default_factory=list)
    bounds: tuple = ()
    sections: list = field(default_factory=list)
    index_size: int = 2
    indices: bytes = b""
    vertices: int = 0
    positions: bytes = b""
    tangents: bytes = b""
    high_precision_tangents: bool = False
    uv_channels: int = 0
    full_precision_uvs: bool = False
    uvs: bytes = b""
    influences: int = 0             # MaxBoneInfluences: bone indices and weights per vertex
    bone_indices: bytes = b""       # vertices x influences u8, into the vertex's section's bone_map
    bone_weights: bytes = b""       # vertices x influences u8, summing to 255
    lods: int = 0
    package: object = None


class _Cur:
    def __init__(self, d, p):
        self.d, self.p = d, p

    def get(self, fmt):
        try:
            v = struct.unpack_from("<" + fmt, self.d, self.p)
        except struct.error:
            raise MeshError("data ends at %d" % self.p) from None
        self.p += struct.calcsize("<" + fmt)
        return v if len(v) > 1 else v[0]

    def raw(self, n):
        if n < 0 or self.p + n > len(self.d):
            raise MeshError("data ends at %d (wants %d bytes)" % (self.p, n))
        b = self.d[self.p:self.p + n]; self.p += n
        return bytes(b)

    def u16s(self):
        n = self.get("i")
        return [self.get("H") for _ in range(n)] if n else []

    def bulk(self, want=None):
        es, n = self.get("ii")
        if want and es not in want:
            raise MeshError("element size %d at %d, expected %s" % (es, self.p - 8, want))
        return es, n, self.raw(es * n)


def _name(pkg, i, number=0):
    """The FName as UE spells it: a number n > 0 is the suffix "_<n-1>" (a slot "NoMaterial_1" is NoMaterial, 2)."""
    if not 0 <= i < len(pkg.names):
        raise MeshError("name index %d" % i)
    return pkg.names[i] + ("_%d" % (number - 1) if number else "")


def read(ua, ue):
    """Raises MeshError, and only that, on malformed input."""
    try:
        return _read(ua, ue)
    except (struct.error, IndexError, KeyError, ValueError) as e:
        raise MeshError("malformed mesh: %s" % e) from e


def _read(ua, ue):
    try:
        pkg = Package.from_bytes(ua, ue)
    except (ValueError, IndexError, struct.error) as e:
        raise MeshError("package: %s" % e) from None
    ex = next((x for x in pkg.exports if x.class_index < 0 and pkg.imports[-x.class_index - 1].object_name == "SkeletalMesh"), None)
    if ex is None:
        raise NotAMesh("no SkeletalMesh export")
    d = ex.data
    r = Reader(d, pkg.names, pkg.imports, pkg.exports)
    while True:
        t = r.tag()
        if t is None:
            break
        if t["size"] < 0:
            raise MeshError("negative property size")
        r.p += t["size"]
    c = _Cur(d, r.p + 4 + 2)                                       # bGuid, strip flags
    m = Mesh(package=pkg)
    m.bounds = c.get("7f")
    for _ in range(c.get("i")):
        m.materials.append(c.get("i"))
        i, n = c.get("ii"); m.slot_names.append(_name(pkg, i, n))
        c.raw(28)                                                  # bSerializeImportedMaterialSlotName, UVChannelInfo
    n = c.get("i")
    for _ in range(n):
        i, num, par = c.get("iii"); m.bones.append((_name(pkg, i, num), par))
    if c.get("i") != n:
        raise MeshError("RawRefBonePose count")
    m.poses = [c.get("10f") for _ in range(n)]
    c.raw(12 * c.get("i"))                                         # name map
    cooked, m.lods = c.get("ii")
    if cooked != 1:
        raise MeshError("not a cooked mesh")
    if m.lods < 1:
        raise MeshError("no LOD")
    c.raw(2)
    cooked_out, inlined = c.get("ii")
    if cooked_out:
        raise MeshError("LOD 0 cooked out")
    c.u16s()                                                       # RequiredBones
    for _ in range(c.get("i")):
        _g, cflags = c.get("BB")
        mat, first, tris, _rt, _mask, _cs, base = c.get("HIIiBiI")
        c.raw(64 * c.get("i"))                                     # ClothMappingData
        bone_map = c.u16s()
        nverts, _maxinf, _cloth = c.get("Iih")
        c.raw(20)                                                  # ClothingData
        if not (cflags & 1):
            for es in (4, 8):
                c.raw(es * c.get("i"))                             # DuplicatedVertices (as converters/bodybones.py)
        m.sections.append(Section(mat, first, tris, base, nverts, bool(c.get("i")), bone_map))
    c.u16s()                                                       # ActiveBoneIndices
    if not inlined:
        raise MeshError("LOD 0 is streamed (not inlined)")
    c.get("I"); c.raw(2)                                           # BuffersSize, strip flags
    m.index_size = c.get("B")
    es, _n, m.indices = c.bulk((2, 4))
    if es != m.index_size:
        raise MeshError("index size %d, elements of %d" % (m.index_size, es))
    stride, m.vertices = c.get("II")
    es, n, m.positions = c.bulk((12,))
    if n != m.vertices or stride != 12:
        raise MeshError("position buffer: stride %d, %d of %d vertices" % (stride, n, m.vertices))
    c.raw(2)
    m.uv_channels, nv, full, high = c.get("IIii")
    m.full_precision_uvs, m.high_precision_tangents = bool(full), bool(high)
    _es, n, m.tangents = c.bulk((16,) if high else (8,))
    _es, n2, m.uvs = c.bulk((8,) if full else (4,))
    if nv != m.vertices or n != nv or n2 != nv * m.uv_channels:
        raise MeshError("vertex buffer counts differ: %d / %d / %d / %d" % (m.vertices, nv, n, n2))
    _skin_weights(c, m)
    top = max(struct.unpack("<%d%s" % (len(m.indices) // m.index_size, "H" if m.index_size == 2 else "I"), m.indices), default=0)
    if top >= m.vertices:
        raise MeshError("index %d beyond %d vertices" % (top, m.vertices))
    for s in m.sections:
        if s.base_vertex + s.vertices > m.vertices:
            raise MeshError("section vertices beyond the vertex buffer")
        if (s.first_index + 3 * s.triangles) * m.index_size > len(m.indices):
            raise MeshError("section beyond the index buffer")
        if any(b >= len(m.bones) for b in s.bone_map):
            raise MeshError("section bone map names a bone beyond %d bones" % len(m.bones))
    return m


def _import_package(pkg, i):
    """The package path an import index lives in ("" for 0, an export, or an import without a package outer), numbered
    names as "Name_N" (a package "/Game/X/M_2" is stored as "/Game/X/M" with number 3)."""
    if i >= 0 or -i - 1 >= len(pkg.imports):
        return ""
    im = pkg.imports[-i - 1]
    while im.outer < 0 and -im.outer - 1 < len(pkg.imports):
        im = pkg.imports[-im.outer - 1]
    if im.class_name != "Package":
        return ""
    return im.object_name + ("_%d" % (im.object_number - 1) if im.object_number else "")


def _readable(v):
    """Property values with what the generic reader cannot read made equal: its error text names the byte offset, which
    differs between two packages of the same mesh (LODInfo ScreenSize, SamplingInfo of real clothes meshes)."""
    if isinstance(v, dict):
        return {k: _readable(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_readable(x) for x in v]
    return "<unread>" if isinstance(v, str) and v.startswith("<err") else v


def fingerprint(ua, ue):
    """{"sha_geo", "vertices", "triangles", "lods", "cloth", "slots", "materials"} of a mesh package. sha_geo covers what
    the mesh is apart from the materials of its slots, read and resolved (name and import indices are local to a
    package, so two identical meshes in two packages differ in their bytes): the tagged properties of the mesh export
    (skeleton, physics asset ...), bounds, slot names, bones and poses, LOD 0's sections, indices, positions, tangents,
    UVs, skin weights, and the morph targets. Two meshes with the same sha_geo look and move alike; only the materials
    of their slots may differ. MeshError like read()."""
    import hashlib, json
    from tkaread.formats import morphtarget
    from tkaread.formats.props import dump_bytes
    m = read(ua, ue)
    pkg = m.package
    h = hashlib.sha256()
    try:
        props = {k: v for k, v in dump_bytes(ua, ue).items() if v.get("class") == "SkeletalMesh"}
    except Exception as e:                                  # the reader's own failures: the mesh cannot be compared
        raise MeshError("properties: %s" % e) from None
    h.update(json.dumps(_readable([v.get("props") for v in props.values()]), sort_keys=True, default=str).encode())
    h.update(struct.pack("<7f", *m.bounds))
    h.update(json.dumps([m.slot_names, m.bones], default=str).encode())
    h.update(b"".join(struct.pack("<10f", *p) for p in m.poses))
    for s in m.sections:
        h.update(struct.pack("<iiiii?", s.material, s.first_index, s.triangles, s.base_vertex, s.vertices, s.disabled))
        h.update(struct.pack("<%dH" % len(s.bone_map), *s.bone_map))
    h.update(struct.pack("<iiii??", m.index_size, m.vertices, m.uv_channels, m.influences, m.high_precision_tangents,
                         m.full_precision_uvs))
    for b in (m.indices, m.positions, m.tangents, m.uvs, m.bone_indices, m.bone_weights):
        h.update(struct.pack("<I", len(b))); h.update(b)
    try:
        morphs = morphtarget.read_package(pkg)
    except morphtarget.MorphError as e:
        raise MeshError(str(e)) from None
    for mo in sorted(morphs, key=lambda x: x.name):
        h.update(mo.name.encode() + b"\0" + mo.deltas)
    ex = next(x for x in pkg.exports if x.class_index < 0 and pkg.imports[-x.class_index - 1].object_name == "SkeletalMesh")
    return {"sha_geo": h.hexdigest(), "object": ex.object_name + ("_%d" % (ex.object_number - 1) if ex.object_number else ""),
            "vertices": m.vertices, "triangles": sum(s.triangles for s in m.sections),
            "lods": m.lods, "cloth": any(s.disabled for s in m.sections), "slots": list(m.slot_names),
            "materials": [_import_package(pkg, i) or None for i in m.materials],
            "material_refs": [_import_ref(pkg, i) for i in m.materials]}


def _import_ref(pkg, i):
    """[package path, object name, class] of a material import (numbered names as "Name_N"), None for none."""
    p = _import_package(pkg, i)
    if not p:
        return None
    im = pkg.imports[-i - 1]
    return [p, im.object_name + ("_%d" % (im.object_number - 1) if im.object_number else ""), im.class_name]


def _skin_weights(c, m):
    """FSkinWeightVertexBuffer: fixed influences per vertex with 8 bit bone indices is all that Jodi and the mods checked use;
    the other layouts are refused by name."""
    c.raw(2)
    variable, m.influences, _nbones, nverts, use16 = c.get("5i")
    if variable:
        raise MeshError("skin weights with variable bones per vertex are not read")
    if use16:
        raise MeshError("skin weights with 16 bit bone indices are not read")
    if not 1 <= m.influences <= 12 or nverts != m.vertices:
        raise MeshError("skin weights: %d influences, %d of %d vertices" % (m.influences, nverts, m.vertices))
    _es, n, data = c.bulk((1,))
    k = m.influences
    if n != nverts * 2 * k:
        raise MeshError("skin weights: %d bytes for %d vertices x %d influences" % (n, nverts, k))
    idx, w = bytearray(nverts * k), bytearray(nverts * k)
    for j in range(k):                                  # per vertex: k indices, then k weights
        idx[j::k] = data[j::2 * k]
        w[j::k] = data[k + j::2 * k]
    m.bone_indices, m.bone_weights = bytes(idx), bytes(w)
