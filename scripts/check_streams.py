"""Check the geometry files of a mod: the data streams of every mesh follow each other without a gap, as in the game.

  python -I scripts/check_streams.py <mod folder>      (exit code 1 on a violation)

In all 12 534 geometry files of the game (138 678 meshes, build 6AECADFD-0781A000) the vertex stream, the indices and
the position stream of a mesh lie directly behind each other: `IndexDataOffset` = `VertexDataSize` and
`VertexPositionDataOffset` = `VertexDataOffset` + `VertexDataSize` + `IndexDataSize` (no alignment).
The game relies on it: if the position stream lies further back (padding), it loses as many bytes at its end as the
gap is wide once the model has been reloaded (teleport, reload of a save) - the last vertex of the mesh gets foreign
values for z / w and becomes a long thin wedge.

Checked: the geometry MBIN (`StreamMetaDataArray`: list header at 0x160, entries of 0x38 bytes) and, if present, the
stream data file next to it (same positions and sizes, the block inside the file).
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(__file__))
import nmsgeo as g  # noqa: E402

META_AT, META_SIZE = 0x160, 0x38


def meta_entries(buf):
    """StreamMetaDataArray of a geometry MBIN: (name, VertexDataSize, IndexDataSize, VertexDataOffset,
    IndexDataOffset, VertexPositionDataOffset, VertexPositionDataSize) per mesh."""
    rel, cnt = struct.unpack_from('<QI', buf, META_AT)
    base = META_AT + rel
    out = []
    for i in range(cnt):
        e = base + i * META_SIZE
        so, sl = struct.unpack_from('<QI', buf, e)
        name = bytes(buf[e + so:e + so + sl]).split(b'\0')[0].decode()
        out.append((name, *struct.unpack_from('<6I', buf, e + 0x18)))
    return out


def check(geo_path):
    """The violations (text) of a geometry file."""
    bad = []
    buf = open(geo_path, 'rb').read()
    data_path = geo_path.replace('.geometry.mbin.pc', '.geometry.data.mbin.pc')
    # names are not unique (the player character has two meshes "LIGHTS") -> compare whole entries
    data = ({(e['name'], e['voff'], e['vsz'], e['isz'], e['poff'], e['psz']) for e in g.DataFile(data_path).entries()}
            if os.path.exists(data_path) else None)
    dsize = os.path.getsize(data_path) if data is not None else None
    for name, vsz, isz, voff, ioff, poff, psz in meta_entries(buf):
        if ioff != vsz:
            bad.append(f'{name}: IndexDataOffset {ioff} != VertexDataSize {vsz}')
        gap = poff - (voff + vsz + isz)
        if gap:
            bad.append(f'{name}: the position stream lies {gap} bytes behind the end of the indices (must follow directly)')
        if data is not None:
            if (name, voff, vsz, isz, poff, psz) not in data:
                bad.append(f'{name}: no entry of the data file with these positions / sizes {(voff, vsz, isz, poff, psz)}')
            if poff + psz > dsize or voff + vsz + isz > dsize:
                bad.append(f'{name}: the streams reach beyond the end of the file ({dsize})')
    return bad, len(meta_entries(buf))


def main():
    mod = sys.argv[1]
    files = sorted(os.path.join(d, f) for d, _, fs in os.walk(mod) for f in fs if f.endswith('.geometry.mbin.pc'))
    if not files:
        print('CHECK no geometry files below', mod)
        return 1
    fail = 0
    for f in files:
        bad, n = check(f)
        rel = os.path.relpath(f, mod)
        if bad:
            fail += 1
            print(f'CHECK ERROR {rel}: {len(bad)} violations in {n} meshes')
            for b in bad[:20]:
                print('   ', b)
        else:
            print(f'CHECK ok {rel}: {n} meshes, streams without gaps')
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
