"""Read and write NMS geometry (game build 6AECADFD-0781A000).

- `*.geometry.data.mbin.pc` is itself an MBIN: header 0x20 bytes, then a list (u64 relative offset, u32 count, mark) of
  `TkMeshData` entries of 0x48 bytes: IdString (list), vertex + index data (list), position data (list), Hash u32,
  pad, IndexDataSize u32, VertexDataSize u32, VertexPositionDataSize u32, pad. List offsets are relative to the field.
- Vertex stream of the player character (stride 20): colour u8 x 4, bones u8 x 4, weights half x 4, mkTangentFrame
  u32. Position stream (stride 16): position half x 4, UV half x 4. Indices u16 directly behind the vertex data.
- mkTangentFrame: normal octahedral in 10 + 10 bits, the tangent as one 8-bit component plus sign and selector bits in
  a basis derived from the normal (decoded from the game's shaders, checked against game meshes).
"""
import struct

import numpy as np

ENTRY = 0x48
VSTRIDE, PSTRIDE = 20, 16
VDT = np.dtype([('col', 'u1', 4), ('joint', 'u1', 4), ('w', '<f2', 4), ('tf', '<u4')])
PDT = np.dtype([('p', '<f2', 4), ('uv', '<f2', 4)])


class DataFile:
    """The stream data file as bytes, with access to its entries."""

    def __init__(self, path):
        self.buf = bytearray(open(path, 'rb').read())
        off, n = struct.unpack_from('<QI', self.buf, 0x20)
        self.base = 0x20 + off
        self.n = n

    def _list(self, at):
        rel, cnt = struct.unpack_from('<QI', self.buf, at)
        return at + rel, cnt

    def entry(self, i):
        e = self.base + i * ENTRY
        so, sl = self._list(e)
        vo, vl = self._list(e + 0x10)
        po, pl = self._list(e + 0x20)
        h, _, isz, vsz, psz = struct.unpack_from('<5I', self.buf, e + 0x30)
        name = bytes(self.buf[so:so + sl]).split(b'\0')[0].decode()
        return dict(i=i, at=e, name=name, hash=h, voff=vo, vlen=vl, poff=po, plen=pl, isz=isz, vsz=vsz, psz=psz)

    def entries(self):
        return [self.entry(i) for i in range(self.n)]

    def mesh(self, e):
        """(vertex array VDT, indices u16, position array PDT) of an entry."""
        v = np.frombuffer(self.buf, VDT, e['vsz'] // VSTRIDE, e['voff'])
        idx = np.frombuffer(self.buf, '<u2', e['isz'] // 2, e['voff'] + e['vsz'])
        p = np.frombuffer(self.buf, PDT, e['psz'] // PSTRIDE, e['poff'])
        return v, idx, p

    def append(self, blob, align=16):
        pad = (-len(self.buf)) % align
        self.buf += b'\0' * pad
        at = len(self.buf)
        self.buf += blob
        return at

    def append_mesh(self, vb, ib, pb, align=16):
        """Append the vertex stream, the indices and the position stream of a mesh as one block; returns (voff, poff).
        The three streams must follow each other without a gap (so in every file of the game, with no alignment).
        With padding in front of the position stream it loses as many bytes at its end as the gap is wide once the
        game has reloaded it: the last vertex gets foreign z / w values -> a thin wedge into the distance
        (check_streams.py tests this)."""
        voff = self.append(vb + ib + pb, align)
        return voff, voff + len(vb) + len(ib)

    def repoint(self, e, voff, vsz, isz, poff, psz):
        """Make an entry point to new (absolute) data."""
        at = e['at']
        struct.pack_into('<QI', self.buf, at + 0x10, voff - (at + 0x10), vsz + isz)
        struct.pack_into('<QI', self.buf, at + 0x20, poff - (at + 0x20), psz)
        struct.pack_into('<3I', self.buf, at + 0x38, isz, vsz, psz)

    def save(self, path):
        open(path, 'wb').write(self.buf)


# --- mkTangentFrame -------------------------------------------------------------------------------------------------

def _octa_decode(u):
    nx = ((u & 1023).astype(np.float64) - 512) / 511
    ny = (((u >> 10) & 1023).astype(np.float64) - 512) / 511
    nz = 1 - abs(nx) - abs(ny)
    neg = nz < 0
    x = np.where(neg, (1 - abs(ny)) * np.sign(nx), nx)
    y = np.where(neg, (1 - abs(nx)) * np.sign(ny), ny)
    n = np.stack([x, y, nz], 1)
    return n / np.linalg.norm(n, axis=1, keepdims=True)


def _basis(n):
    c = abs(n[:, 1]) > abs(n[:, 2])
    t1 = np.where(c[:, None], np.stack([n[:, 1], -n[:, 0], 0 * n[:, 0]], 1),
                  np.stack([n[:, 2], 0 * n[:, 0], -n[:, 0]], 1))
    t1 /= np.maximum(np.linalg.norm(t1, axis=1, keepdims=True), 1e-12)
    return t1, np.cross(t1, n)


A_SCALE = 0.0027729678


def tf_decode(u):
    """u32 array -> (N, T, sign of the bitangent +-1)."""
    u = u.astype(np.int64)
    n = _octa_decode(u)
    a = ((u >> 20) & 255) * A_SCALE
    b = np.sqrt(np.maximum(0, 1 - a * a))
    s28 = np.where((u >> 28) & 1, 1.0, -1.0)
    s29 = np.where((u >> 29) & 1, 1.0, -1.0)
    b30 = ((u >> 30) & 1).astype(bool)
    s31 = np.where((u >> 31) & 1, 1.0, -1.0)
    t1, t2 = _basis(n)
    t = t1 * (s29 * np.where(b30, b, a))[:, None] + t2 * (s28 * np.where(b30, a, b))[:, None]
    return n, t, s31


def tf_encode(n, t, sign):
    """N, T (k x 3 each, NMS axes), sign +-1 -> u32 array. T is made orthogonal to N."""
    n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    # octahedron
    s = abs(n).sum(1, keepdims=True)
    p = n / s
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    neg = z < 0
    sx = np.where(x >= 0, 1.0, -1.0); sy = np.where(y >= 0, 1.0, -1.0)
    ex = np.where(neg, (1 - abs(y)) * sx, x)
    ey = np.where(neg, (1 - abs(x)) * sy, y)
    qx = np.clip(np.round(ex * 511 + 512), 1, 1023).astype(np.int64)
    qy = np.clip(np.round(ey * 511 + 512), 1, 1023).astype(np.int64)
    u = qx | (qy << 10)
    nd = _octa_decode(u)                      # express the tangent in the basis of the *decoded* normal
    t = t - nd * (t * nd).sum(1, keepdims=True)
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-12)
    t1, t2 = _basis(nd)
    c1 = (t * t1).sum(1); c2 = (t * t2).sum(1)
    b30 = abs(c1) > abs(c2)                    # then c2 is the small component (a), c1 = +-b
    small = np.where(b30, c2, c1)
    big = np.where(b30, c1, c2)
    qa = np.clip(np.round(abs(small) / A_SCALE), 0, 255).astype(np.int64)
    s29 = np.where(b30, big, small) >= 0      # sign of the t1 component
    s28 = np.where(b30, small, big) >= 0      # sign of the t2 component
    u = u | (qa << 20) | (s28.astype(np.int64) << 28) | (s29.astype(np.int64) << 29) | \
        (b30.astype(np.int64) << 30) | ((np.asarray(sign) > 0).astype(np.int64) << 31)
    return u.astype(np.uint32)


def name_hash(name):
    """The hash of scene nodes (NameHash) and meshes (HASH, StreamMetaData Hash): Jenkins one-at-a-time over the name
    in upper case (checked against headatlas.scene: joints and meshes)."""
    h = 0
    for c in name.upper().encode():
        h = (h + c) & 0xffffffff; h = (h + (h << 10)) & 0xffffffff; h ^= h >> 6
    h = (h + (h << 3)) & 0xffffffff; h ^= h >> 11; h = (h + (h << 15)) & 0xffffffff
    return h


def quat_xyzw(R):
    """Rotation matrix -> quaternion (x, y, z, w)."""
    m = R; t = np.trace(m)
    if t > 0:
        s = np.sqrt(t + 1.0) * 2
        return [(m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s, 0.25 * s]
    if m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = np.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        return [0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s, (m[2, 1] - m[1, 2]) / s]
    if m[1, 1] > m[2, 2]:
        s = np.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        return [(m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s, (m[0, 2] - m[2, 0]) / s]
    s = np.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
    return [(m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s, (m[1, 0] - m[0, 1]) / s]


def local_bind(skel, skel_jodi):
    """{joint index: (rotation xyzw, scale xyz, translation xyz)} - the local rest pose relative to the parent bone,
    as TkJointBindingData BindRotate / BindScale / BindTranslate hold it (checked on the player character: the knee's
    T = the length of the thigh)."""
    par = {j['name']: j['parent'] for j in skel}
    W = {j['name']: np.array(j['bind']) for j in skel}
    W.update({j['name']: np.array(j['bind']) for j in skel_jodi})
    out = {}
    for j in skel_jodi:
        p = par.get(j['name'])
        L = (np.linalg.inv(W[p]) @ W[j['name']]) if p in W else W[j['name']]
        R = L[:3, :3]; sc = np.linalg.norm(R, axis=0)
        out[j['index']] = (quat_xyzw(R / sc), list(sc), list(L[:3, 3]))
    return out


def set_scene_joints(root, skel, skel_jodi):
    """JOINT nodes of a scene (ElementTree of its MXML): TransX/Y/Z = Jodi's local offset (the scene carries the local
    rest pose, checked on the player character and headatlas; the rotations are the same for Jodi). Returns the
    number of joints set."""
    loc = local_bind(skel, skel_jodi)
    by_name = {j['name']: j['index'] for j in skel}
    n = 0
    for node in root.iter('Property'):
        nm = node.find("Property[@name='Name']"); ty = node.find("Property[@name='Type']")
        if nm is None or ty is None or ty.get('value') != 'JOINT' or by_name.get(nm.get('value')) not in loc:
            continue
        t = loc[by_name[nm.get('value')]][2]
        tr = node.find("Property[@name='Transform']")
        for a, x in zip('XYZ', t):
            tr.find(f"Property[@name='Trans{a}']").set('value', f'{x:.6f}')
        n += 1
    return n
