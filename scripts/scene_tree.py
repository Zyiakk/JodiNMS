"""Write the node tree of an extracted *.scene.mbin (MBIN layout of game build 6AECADFD-0781A000) as JSON.

  scene_tree.py <file.scene.mbin> <out.json>

Read only. Per node: depth, name, type, f = transform (RotX/Y/Z in degrees, ScaleX/Y/Z, TransX/Y/Z in m), attrs,
at (position in the file). Layout: header 0x20 bytes, then the root node; a node is 0x80 bytes: attribute list (+0x00),
child list (+0x10), name (+0x30), type (16 characters at +0x40), nine transform floats (+0x50).
"""
import json
import struct
import sys

d = open(sys.argv[1], 'rb').read()


def lst(p):
    """A list or string: u64 offset relative to the field, u32 count, u32 mark 0xAAAAAA01."""
    off, n, _ = struct.unpack_from('<QII', d, p)
    return (p + off if n else 0), n


def vstr(p):
    a, n = lst(p)
    return d[a:a + n].split(b'\0')[0].decode() if n else ''


def node(p, depth, out):
    attrs = {}
    a, n = lst(p)
    for i in range(n):
        q = a + i * 0x20
        attrs[d[q:q + 16].split(b'\0')[0].decode()] = vstr(q + 16)
    name = vstr(p + 0x30)
    typ = d[p + 0x40:p + 0x50].split(b'\0')[0].decode()
    f = struct.unpack_from('<9f', d, p + 0x50)
    out.append(dict(depth=depth, name=name, type=typ, f=[round(x, 4) for x in f], attrs=attrs, at=p))
    c, n = lst(p + 0x10)
    for i in range(n):
        node(c + i * 0x80, depth + 1, out)


out = []
node(0x20, 0, out)
json.dump(out, open(sys.argv[2], 'w'), indent=0)
