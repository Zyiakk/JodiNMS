"""A cooked Texture2D (UE 4.27) read and written: the export's tagged properties, then (checked on real paks 2026-10-30)

    bSerializeGuid i32 | StripFlags u8 u8 (UTexture) | StripFlags u8 u8 (UTexture2D) | bCooked i32
    FName PixelFormat | SkipOffset i64 (absolute position after the platform data)
    FTexturePlatformData: SizeX i32, SizeY i32, PackedData u32, FString "PF_…", [OptData 8 B if bit 30],
        FirstMip i32, NumMips i32, per mip: bCooked i32, BulkData header (Flags u32, ElementCount + SizeOnDisk i32
        (i64 with flag 0x2000), Offset i64), inline data, SizeX/Y/Z i32
    bIsVirtual i32 | FName None | …

A cooked TextureCube (parse_cube) is the same after its own class: PackedData bit 31 (BitMask_CubeMap, engine) with
6 slices, and each mip's data holds the six faces one after the other (+X, -X, +Y, -Y, +Z, -Z, D3D's order).

Mip storage: inline (flags 0x48, offset = absolute position in .uasset + .uexp), .ubulk (0x10501, offset in the
.ubulk; mips above 64 px of a streamable texture), .uptnl (0x10d01; mip 0 of an 8192 texture). The package itself is
read and written by uasset_pkg (lossless; offsets and BulkDataStartOffset recomputed)."""
import struct
from dataclasses import dataclass, field
import tkaread.converters  # noqa: F401
import uasset_pkg
from uasset_props import clsname, read_summary_bytes

INLINE, UBULK, UPTNL = 0x48, 0x10501, 0x10D01
STREAM_MIN = 64                     # mips above this size (px) go to the .ubulk of a streamable texture
UPTNL_MIN = 8192                    # mip 0 of this size goes to the .uptnl
ENUMS = {"CompressionSettings": "TextureCompressionSettings", "LODGroup": "TextureGroup", "MipGenSettings": "TextureMipGenSettings"}
BOOLS = ("NeverStream", "SRGB")
BLOCK = {"PF_DXT1", "PF_DXT3", "PF_DXT5", "PF_BC4", "PF_BC5", "PF_BC7"}
CUBE_BIT, OPT_BIT = 0x80000000, 0x40000000   # FTexturePlatformData::PackedData (engine): cube map, has OptData


class TextureError(Exception):
    pass


@dataclass
class Mip:
    w: int
    h: int
    data: bytes
    where: str = "inline"           # inline | ubulk | uptnl


@dataclass
class CookedTexture:
    pkg: object
    export: int                     # index into pkg.exports
    tags: list                      # [(name, type, raw bytes)] of the tagged properties, without the closing None
    props: dict                     # name -> value of the properties in ENUMS and BOOLS
    pre: bytes                      # guid flag, strip flags, bCooked
    fmt: str
    size: tuple
    packed: int
    opt: bytes
    first_mip: int
    mips: list = field(default_factory=list)
    tail: bytes = b""               # FName None and whatever follows bIsVirtual

    def mip_bytes(self, i):
        return self.mips[i].data

    @property
    def faces(self):
        """Images per mip: 6 for a cube map, else 1."""
        return 6 if self.packed & CUBE_BIT else 1


def _fname(names, d, p):
    i, n = struct.unpack_from("<ii", d, p)
    s = names[i] if 0 <= i < len(names) else "?"
    return (s if n == 0 else "%s_%d" % (s, n - 1)), p + 8


def _tags(d, names):
    """Tagged properties of an export: [(name, type, raw)], value dict, and where they end (after None)."""
    p, out, vals = 0, [], {}
    while True:
        start = p
        name, p = _fname(names, d, p)
        if name == "None":
            return out, vals, p
        typ, p = _fname(names, d, p)
        size, _idx = struct.unpack_from("<ii", d, p); p += 8
        val = None
        if typ == "StructProperty":
            p += 8 + 16
        elif typ == "BoolProperty":
            val = bool(d[p]); p += 1
        elif typ in ("ByteProperty", "EnumProperty"):
            enum, p = _fname(names, d, p)
        elif typ in ("ArrayProperty", "SetProperty"):
            p += 8
        elif typ == "MapProperty":
            p += 16
        has_guid = d[p]; p += 1 + (16 if has_guid else 0)
        if typ in ("ByteProperty", "EnumProperty") and size == 8:
            val, _ = _fname(names, d, p)
        p += size
        out.append((name, typ, d[start:p]))
        if name in ENUMS or name in BOOLS:
            vals[name] = val


def _texture_export(ua, cls_name="Texture2D"):
    _d, names, imps, exps, _ = read_summary_bytes(ua)
    for i, (on, cls, *_r) in enumerate(exps):
        if clsname(cls, imps, exps) == cls_name:
            return i, on
    raise TextureError("no %s export" % cls_name)


def parse_cube(ua, ue, ubulk=None, uptnl=None):
    """A cooked TextureCube (read only; rebuild is for Texture2D)."""
    tex = parse(ua, ue, ubulk, uptnl, "TextureCube")
    if tex.faces != 6:
        raise TextureError("TextureCube without the cube map bit")
    return tex


def parse(ua, ue, ubulk=None, uptnl=None, cls_name="Texture2D"):
    pkg = uasset_pkg.Package.from_bytes(ua, ue)
    idx, _name = _texture_export(ua, cls_name)
    d = pkg.exports[idx].data
    tags, vals, p = _tags(d, pkg.names)
    pre = d[p:p + 12]; p += 12
    fmt_name, p = _fname(pkg.names, d, p)
    p += 8                                              # SkipOffset
    sx, sy, packed = struct.unpack_from("<iiI", d, p); p += 12
    n = struct.unpack_from("<i", d, p)[0]
    fmt = d[p + 4:p + 3 + n].decode("ascii"); p += 4 + n
    opt = b""
    if packed & OPT_BIT:
        opt = d[p:p + 8]; p += 8
    first, nm = struct.unpack_from("<ii", d, p); p += 8
    mips = []
    for _ in range(nm):
        p += 4                                          # bCooked
        fl = struct.unpack_from("<I", d, p)[0]; p += 4
        if fl & 0x2000:
            _cnt, size = struct.unpack_from("<qq", d, p); p += 16
        else:
            _cnt, size = struct.unpack_from("<ii", d, p); p += 8
        off = struct.unpack_from("<q", d, p)[0]; p += 8
        if not (fl & 0x1) and not (fl & 0x100) and not (fl & 0x20):
            data, where = d[p:p + size], "inline"; p += size
        elif fl & 0x800:
            if uptnl is None:
                raise TextureError("mip in the .uptnl, which is missing")
            data, where = uptnl[off:off + size], "uptnl"
        elif fl & 0x100:
            if ubulk is None:
                raise TextureError("mip in the .ubulk, which is missing")
            data, where = ubulk[off:off + size], "ubulk"
        else:
            raise TextureError("mip storage 0x%x is not handled" % fl)
        mw, mh, _mz = struct.unpack_from("<iii", d, p); p += 12
        mips.append(Mip(mw, mh, bytes(data), where))
    virtual = struct.unpack_from("<i", d, p)[0]; p += 4
    if virtual:
        raise TextureError("virtual textures are not handled")
    return CookedTexture(pkg, idx, tags, vals, pre, fmt, (sx, sy), packed, opt, first, mips, d[p:])


def _bool_tag(pkg, name, value):
    return struct.pack("<ii", pkg.name_index(name), 0) + struct.pack("<ii", pkg.name_index("BoolProperty"), 0) + struct.pack("<ii", 0, 0) \
        + bytes([1 if value else 0, 0])


def _enum_tag(pkg, name, value):
    return struct.pack("<ii", pkg.name_index(name), 0) + struct.pack("<ii", pkg.name_index("ByteProperty"), 0) + struct.pack("<ii", 8, 0) \
        + struct.pack("<ii", pkg.name_index(ENUMS[name]), 0) + b"\0" + struct.pack("<ii", pkg.name_index(value), 0)


DEFAULTS = {"NeverStream": False, "SRGB": True, "CompressionSettings": "TC_Default", "LODGroup": "TEXTUREGROUP_World",
            "MipGenSettings": "TMGS_FromTextureGroup"}


def _props_bytes(tex, props):
    """The tagged properties with the given ones set (a default value removes the tag, as the cook writes it)."""
    pkg = tex.pkg
    want = dict(props)
    out = []
    for name, typ, raw in tex.tags:
        if name in want:
            v = want.pop(name)
            if v is None or v == DEFAULTS.get(name):
                continue
            out.append(_bool_tag(pkg, name, v) if name in BOOLS else _enum_tag(pkg, name, v))
        else:
            out.append(raw)
    for name, v in want.items():
        if v is None or v == DEFAULTS.get(name):
            continue
        out.append(_bool_tag(pkg, name, v) if name in BOOLS else _enum_tag(pkg, name, v))
    return b"".join(out) + struct.pack("<ii", pkg.name_index("None"), 0)


def storage(i, w, h, stream):
    if not stream:
        return "inline"
    if i == 0 and max(w, h) >= UPTNL_MIN:
        return "uptnl"
    return "ubulk" if max(w, h) > STREAM_MIN else "inline"


def rebuild(tex, mips=None, fmt=None, props=None, stream=None):
    """-> (uasset, uexp, ubulk or None, uptnl or None). mips: [Mip] (default: the texture's own, where kept as read);
    fmt: pixel format; props: {name: value} to set (None or the default removes it); stream: where the mips go
    (None: keep each mip where it was)."""
    pkg = tex.pkg
    mips = list(mips if mips is not None else tex.mips)
    fmt = fmt or tex.fmt
    if stream is not None:
        mips = [Mip(m.w, m.h, m.data, storage(i, m.w, m.h, stream)) for i, m in enumerate(mips)]
    props_b = _props_bytes(tex, props or {})
    fmt_fn = struct.pack("<ii", pkg.name_index(fmt), 0)
    pkg.name_index("None")
    fs = fmt.encode("ascii") + b"\0"
    w0, h0 = (mips[0].w, mips[0].h) if mips else tex.size

    def body(base):
        """Export bytes with absolute offsets for an export that starts at base."""
        out = bytearray(props_b + tex.pre + fmt_fn)
        skip_at = len(out); out += b"\0" * 8
        out += struct.pack("<iiI", w0, h0, tex.packed) + struct.pack("<i", len(fs)) + fs + tex.opt
        out += struct.pack("<ii", 0, len(mips))
        ub, opt_ = bytearray(), bytearray()
        for m in mips:
            out += struct.pack("<i", 1)
            n = len(m.data)
            if m.where == "inline":
                out += struct.pack("<Iiiq", INLINE, n, n, base + len(out) + 4 + 4 + 4 + 8) + m.data
            elif m.where == "ubulk":
                out += struct.pack("<Iiiq", UBULK, n, n, len(ub)); ub += m.data
            else:
                out += struct.pack("<Iiiq", UPTNL, n, n, len(opt_)); opt_ += m.data
            out += struct.pack("<iii", m.w, m.h, 1)
        out += struct.pack("<i", 0)                     # bIsVirtual
        struct.pack_into("<q", out, skip_at, base + len(out))
        out += tex.tail
        return bytes(out), bytes(ub) or None, bytes(opt_) or None

    e = pkg.exports[tex.export]
    data, ub, opt_ = body(0)
    e.data = data
    ua, _ue = pkg.write()                               # the header with every name added: now the export's offset is known
    base = len(ua) + sum(len(x.data) for x in pkg.exports[:tex.export])
    e.data, ub, opt_ = body(base)
    ua, ue = pkg.write()
    return ua, ue, ub, opt_
