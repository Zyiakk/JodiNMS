"""A small GVAS reader (UE 4.27) for AltUI_Looks.sav: the properties, recursively, as Python values.

  python -I scripts/gvas_props.py <save> [look name]   -> JSON on stdout

Structs -> dict, arrays -> list, maps -> dict (keys as text), unknown types -> None (skipped by their size).
Member names of Blueprint structs are cut back (Worn_2_<GUID> -> Worn).
Read a copy of the save, never the file the game may be writing.
"""
import json
import re
import struct
import sys

MEMBER = re.compile(r'_\d+_[0-9A-F]{32}$')


class R:
    def __init__(self, d, p=0):
        self.d, self.p = d, p

    def i32(self): v = struct.unpack_from('<i', self.d, self.p)[0]; self.p += 4; return v
    def i64(self): v = struct.unpack_from('<q', self.d, self.p)[0]; self.p += 8; return v
    def f32(self): v = struct.unpack_from('<f', self.d, self.p)[0]; self.p += 4; return v
    def u8(self): v = self.d[self.p]; self.p += 1; return v
    def skip(self, n): self.p += n

    def fstr(self):
        n = self.i32()
        if n == 0:
            return ''
        if n > 0:
            s = self.d[self.p:self.p + n - 1].decode('utf-8', 'replace'); self.p += n; return s
        s = self.d[self.p:self.p - 2 * n - 2].decode('utf-16-le'); self.p += -2 * n; return s


def value(r, typ, size, extra, in_container=False):
    """The value of a type; extra = struct name or inner type."""
    if typ == 'IntProperty': return r.i32()
    if typ == 'Int64Property': return r.i64()
    if typ == 'FloatProperty': return r.f32()
    if typ == 'DoubleProperty': v = struct.unpack_from('<d', r.d, r.p)[0]; r.p += 8; return v
    if typ in ('StrProperty', 'NameProperty', 'EnumProperty', 'ObjectProperty'): return r.fstr()
    if typ == 'BoolProperty': return bool(r.u8())
    if typ == 'ByteProperty':
        if extra in (None, 'None') or size == 1: return r.u8()
        return r.fstr()
    if typ == 'StructProperty': return struct_value(r, extra)
    raise ValueError(typ)


def struct_value(r, sname):
    if sname == 'LinearColor': return [r.f32() for _ in range(4)]
    if sname == 'Vector': return [r.f32() for _ in range(3)]
    if sname == 'Rotator': return [r.f32() for _ in range(3)]
    if sname == 'Vector2D': return [r.f32() for _ in range(2)]
    if sname == 'Quat': return [r.f32() for _ in range(4)]
    if sname == 'Guid': g = r.d[r.p:r.p + 16].hex(); r.p += 16; return g
    if sname == 'Color': c = list(r.d[r.p:r.p + 4]); r.p += 4; return c
    return props(r)


def map_struct(r):
    """A struct as a map value comes without its type: a property list when a name with a type follows, else a
    LinearColor."""
    q = r.p
    try:
        r.fstr(); t = r.fstr()
        ok = t.endswith('Property')
    except Exception:
        ok = False
    r.p = q
    return props(r) if ok else [r.f32() for _ in range(4)]


def props(r):
    out = {}
    while True:
        name = r.fstr()
        if name == 'None' or name == '':
            return out
        typ = r.fstr(); size = r.i64()
        key = MEMBER.sub('', name)
        if typ == 'StructProperty':
            sname = r.fstr(); r.skip(16); r.skip(1)
            end = r.p + size; out[key] = struct_value(r, sname); r.p = end
        elif typ == 'BoolProperty':
            v = r.u8(); r.skip(1); out[key] = bool(v)
        elif typ in ('ByteProperty', 'EnumProperty'):
            ename = r.fstr(); r.skip(1); end = r.p + size
            out[key] = r.fstr() if (typ == 'EnumProperty' or ename != 'None') else r.u8(); r.p = end
        elif typ == 'ArrayProperty':
            inner = r.fstr(); r.skip(1); end = r.p + size
            n = r.i32()
            if inner == 'StructProperty':
                r.fstr(); r.fstr(); r.i64(); sname = r.fstr(); r.skip(17)
                out[key] = [struct_value(r, sname) for _ in range(n)]
            else:
                try:
                    out[key] = [value(r, inner, None, None, True) for _ in range(n)]
                except ValueError:
                    out[key] = None
            r.p = end
        elif typ == 'MapProperty':
            kt = r.fstr(); vt = r.fstr(); r.skip(1); end = r.p + size
            r.i32(); n = r.i32(); m = {}
            try:
                for _ in range(n):
                    k = value(r, kt, None, 'Guid' if kt == 'StructProperty' else None, True)
                    v = map_struct(r) if vt == 'StructProperty' else value(r, vt, None, None, True)
                    m[str(k)] = v
                out[key] = m
            except Exception:
                out[key] = None
            r.p = end
        else:
            r.skip(1); end = r.p + size
            try:
                out[key] = value(r, typ, size, None)
            except ValueError:
                out[key] = None
            r.p = end


def read(path):
    d = open(path, 'rb').read()
    assert d[:4] == b'GVAS'
    r = R(d, 4)
    r.i32(); r.i32()                       # save version, package version
    r.skip(2 * 3); r.i32(); r.fstr()       # engine version + build + branch
    r.i32(); n = r.i32(); r.skip(20 * n)   # custom versions
    r.fstr()                               # save class
    return props(r)


if __name__ == '__main__':
    p = read(sys.argv[1])
    if len(sys.argv) > 2:
        p = [lk for lk in (p.get('Looks') or p.get('looks') or []) if any(v == sys.argv[2] for v in lk.values())]
    print(json.dumps(p, indent=1, ensure_ascii=False))
