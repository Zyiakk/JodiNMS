"""Build Jodi as a sub-scene of the player character of her own, after the pattern of the game's equipment parts
(`_Head_Atlas` and the like).

  python -I scripts/build_part.py <jodi_tex.npz> <mod folder>

Environment: MBINCOMPILER, SKEL (nms/skeleton.json), SKEL_JODI (Jodi's skeleton), PART_SCENE / PART_GEOMETRY /
PART_DESCRIPTOR (the template: MXML of headatlas.scene / .geometry / .descriptor, only read).

What matters (each point was found in the game, by trial or by reading its files):
- Skeleton: the sub-scene carries a copy of the player's skeleton (same JOINTHASH) and follows its animation.
  JointBindings and the scene's joints of the 68 core bones = Jodi's rest pose (InvBindMatrix; BindTranslate / Rotate /
  Scale and TransX/Y/Z local to the parent bone).
- A group `_Jodi_Main` with a descriptor file of its own (`_JODI_` / `_JODI_MAIN`, also the top entry of
  ProcGenNodeNames); without this choice the group stays invisible.
- Hashes (NameHash, HASH) as in the game: Jenkins one-at-a-time over the name in upper case (nmsgeo.name_hash).
- Geometry header: VertexCount / IndexCount = the sums; per mesh consecutive ranges (MeshVertRStart/End <->
  VERTRSTART/ENDPHYSICS, BATCHSTARTPHYSI = index start in the whole buffer), hulls (the 8 corners of the AABB per mesh).
- Stream data file: per mesh the vertex stream, the indices and the position stream follow each other **without a
  gap** (nmsgeo.append_mesh); padding in front of the position stream gives wedges from the last vertex once the game
  has reloaded the model.
- Pieces per material group and body region, at most MAXJ bones (the player character never uses more per mesh) and
  fewer than 65536 vertices; the vertex layout of the parts (stride 16: joints u8 x 4, weights f16 x 4, tangent frame
  u32; position / UV f16 x 4).
- JointExtents are taken over from the template. The game builds the figure's moving bounds from the extents of the
  player character and of all its sub-scenes together, so Jodi is covered as long as she stays inside the game
  figure's own bounds (roughly +-0.7 m wide, 2.2 m high). A look that reaches far beyond (wings, a train) would need
  extents of its own here: per bone min / max / centre of the vertices it weighs most, in the bone's space.
Output: <mod>/models/common/player/playercharacter/parts/jodi/jodi.{scene,geometry,geometry.data,descriptor}.mbin(.pc).
The reference to the sub-scene is put into the player scene by build_mod.py.
"""
import base64
import copy
import json
import os
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import nmsgeo as g  # noqa: E402

NPZ, MOD = sys.argv[1:3]
MBC = os.environ['MBINCOMPILER']
REL = 'models/common/player/playercharacter/parts/jodi'
GAME = 'MODELS\\COMMON\\PLAYER\\PLAYERCHARACTER\\PARTS\\JODI\\JODI'
MAXJ = 30
MAXV = 65000                                 # vertices per mesh (16-bit indices)
GROUP, DTYPE = '_Jodi_Main', '_JODI_'        # the inner group = the descriptor's choice (like _Head_Atlas / _HEAD_)
REGIONS = ['head', 'upper', 'legs', 'lhand', 'rhand']
VDT16 = np.dtype([('joint', 'u1', 4), ('w', '<f2', 4), ('tf', '<u4')])

one = lambda e, n: next(c for c in e if c.get('name') == n)


def region(name):
    for s in 'lr':
        if f'{s}_hand' in name or f'{s}_arm_Wrist' in name:
            return s + 'hand'
    if 'neck' in name or 'head' in name.lower():
        return 'head'
    return 'legs' if '_leg_' in name else 'upper'


def tangents(P, UV, t, N):
    e1 = P[t[:, 1]] - P[t[:, 0]]; e2 = P[t[:, 2]] - P[t[:, 0]]
    d1 = UV[t[:, 1]] - UV[t[:, 0]]; d2 = UV[t[:, 2]] - UV[t[:, 0]]
    r = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]; r = np.where(abs(r) < 1e-12, 1e-12, r)
    T = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) / r[:, None]; B = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) / r[:, None]
    TT = np.zeros_like(P); BB = np.zeros_like(P)
    for k in range(3):
        np.add.at(TT, t[:, k], T); np.add.at(BB, t[:, k], B)
    TT -= N * (TT * N).sum(1, keepdims=True)
    bad = np.linalg.norm(TT, axis=1) < 1e-9
    TT[bad] = np.cross(N[bad], [0.0, 1.0, 0.0]) + 1e-6
    TT /= np.linalg.norm(TT, axis=1, keepdims=True)
    s = np.sign((np.cross(N, TT) * BB).sum(1)); s[s == 0] = 1
    return TT, s


def mbc(path):
    subprocess.run([MBC, 'convert', '-y', '-q', '-f', '-d', os.path.dirname(path), path], check=True, capture_output=True)


def set_list(parent, name, values, fmt=str):
    """Replace a list of plain values (<Property name=X value=.. _index=i/>)."""
    lst = one(parent, name)
    for c in list(lst):
        lst.remove(c)
    for i, v in enumerate(values):
        ET.SubElement(lst, 'Property', {'name': name, 'value': fmt(v), '_index': str(i)})


def set_vec4_list(parent, name, values):
    lst = one(parent, name)
    for c in list(lst):
        lst.remove(c)
    for i, v in enumerate(values):
        e = ET.SubElement(lst, 'Property', {'name': name, '_index': str(i)})
        for k, x in zip('XYZW', v):
            ET.SubElement(e, 'Property', {'name': k, 'value': f'{float(x):.9g}'})


def split_big(tris, mask):
    """Masks of consecutive runs of the triangles in `mask`, each with at most MAXV vertices (the head of a high-poly
    body alone can have more vertices than one mesh holds)."""
    ids = np.where(mask)[0]
    out = []
    while len(ids):
        _, first = np.unique(tris[ids].reshape(-1), return_index=True)     # the corner at which each vertex first appears
        new = np.zeros(len(ids), int)
        np.add.at(new, first // 3, 1)                                       # new vertices per triangle
        n = max(1, int(np.searchsorted(np.cumsum(new), MAXV, side='right')))
        m = np.zeros(len(mask), bool); m[ids[:n]] = True
        out.append(m); ids = ids[n:]
    return out


def chunks_of(tris, tgroup, treg, J, W, jbind):
    def stats(mask):
        u = np.unique(tris[mask]); jl = J[u]; wl = W[u]
        return len(u), len(np.unique(jbind[jl[wl > 0]]))
    out = []
    for gi in np.unique(tgroup):
        parts = []
        for reg in REGIONS:
            m = (tgroup == gi) & (treg == reg)
            if not m.any():
                continue
            if stats(m)[0] > MAXV:
                parts += [[p, f'{reg}.{k + 1}'] for k, p in enumerate(split_big(tris, m))]
            else:
                parts.append([m, reg])
        merged = True
        while merged:
            merged = False; best = None
            for a in range(len(parts)):
                for b in range(a + 1, len(parts)):
                    nv, nj = stats(parts[a][0] | parts[b][0])
                    if nj <= MAXJ and nv < 65536 and (best is None or nv < best[0]):
                        best = (nv, a, b)
            if best:
                _, a, b = best
                parts[a] = [parts[a][0] | parts[b][0], parts[a][1] + '+' + parts[b][1]]
                del parts[b]; merged = True
        for m, name in parts:
            nv, nj = stats(m)
            assert nj <= MAXJ and nv < 65536, (gi, name, nv, nj)
            out.append((gi, name, m))
    return out


def main():
    d = np.load(NPZ)
    P, N, UV, J, W, tris = d['P'], d['N'], d['UV'], d['J'], d['W'], d['tris']
    tgroup = d['group']; gmat = list(d['group_material']); gnames = list(d['groups'])
    jnames = list(d['joints'])
    sk = json.load(open(os.environ['SKEL']))
    idx = {j['name']: j['index'] for j in sk}
    jbind = np.array([idx[n] for n in jnames])
    T, uvsign = tangents(P, UV, tris, N)
    sign = -uvsign
    acc = np.zeros((len(tris), len(jnames)))
    for k in range(3):
        for c in range(4):
            np.add.at(acc, (np.arange(len(tris)), J[tris[:, k], c]), W[tris[:, k], c])
    treg = np.array([region(jnames[i]) for i in acc.argmax(1)])
    chunks = chunks_of(tris, tgroup, treg, J, W, jbind)

    # build the meshes
    meshes = []
    vcur = icur = 0
    skin_layout = []
    for n_, (gi, reg, mask) in enumerate(chunks):
        sel = tris[mask]
        used = np.unique(sel)
        remap = -np.ones(len(P), int); remap[used] = np.arange(len(used))
        t = remap[sel]
        jl = J[used]; wl = W[used]
        js = np.unique(jbind[jl[wl > 0]])
        loc = {b: k for k, b in enumerate(js)}
        lj = np.vectorize(lambda b: loc.get(b, 0))(jbind[jl]) * (wl > 0)
        v = np.zeros(len(used), VDT16)
        v['joint'] = lj; v['w'] = wl; v['tf'] = g.tf_encode(N[used], T[used], sign[used])
        p = np.zeros(len(used), g.PDT)
        p['p'][:, :3] = P[used]; p['p'][:, 3] = 1
        p['uv'][:, :2] = UV[used]; p['uv'][:, 3] = 1
        name = f'Jodi{gnames[gi].capitalize()}{n_}'
        lo, hi = P[used].min(0), P[used].max(0)
        meshes.append(dict(name=name, vb=v.tobytes(), ib=t.astype('<u2').tobytes(), pb=p.tobytes(), nv=len(used),
                           ni=t.size, vstart=vcur, istart=icur, skin0=len(skin_layout), js=js, lo=lo, hi=hi,
                           material=gmat[gi], hash=g.name_hash(name)))
        skin_layout += [int(x) for x in js]
        vcur += len(used); icur += t.size
        print(f'PART {name:16s} {gnames[gi]}/{reg:16s} verts {len(used):6d} tris {len(t):6d} joints {len(js):2d}')

    work = os.path.join(MOD, '..', 'part_tmp'); shutil.rmtree(work, ignore_errors=True); os.makedirs(work)
    # 1. the stream data file
    root = ET.Element('Data', {'template': 'cTkGeometryStreamData'})
    arr = ET.SubElement(root, 'Property', {'name': 'StreamDataArray'})
    for i, m in enumerate(meshes):
        e = ET.SubElement(arr, 'Property', {'name': 'StreamDataArray', 'value': 'TkMeshData', '_index': str(i)})
        for k, val in (('IdString', m['name'].upper()), ('Hash', str(m['hash'])), ('VertexDataSize', str(len(m['vb']))),
                       ('VertexPositionDataSize', str(len(m['pb']))), ('IndexDataSize', str(len(m['ib']))),
                       ('MeshDataStream', base64.b64encode(bytes(16)).decode()),      # a placeholder, see below
                       ('MeshPositionDataStream', base64.b64encode(bytes(16)).decode())):
            ET.SubElement(e, 'Property', {'name': k, 'value': val})
    dpath = os.path.join(work, 'jodi.geometry.data.MXML')
    ET.ElementTree(root).write(dpath, encoding='utf-8', xml_declaration=True)
    mbc(dpath)
    dbin = os.path.join(work, 'jodi.geometry.data.MBIN.PC')
    # Convert with placeholders, then append the real streams of each mesh as one block and repoint the entries.
    # The order without a gap decides: vertex stream, indices, position stream directly behind each other, as in every
    # file of the game (there without any alignment). With the position stream aligned to 16 bytes behind the indices,
    # the padding cost the last vertex of the mesh its z / w values after a reload (thin wedges).
    D = g.DataFile(dbin)
    ents = {e['name']: e for e in D.entries()}
    for m in meshes:
        e = ents[m['name'].upper()]
        voff, poff = D.append_mesh(m['vb'], m['ib'], m['pb'])
        D.repoint(e, voff, len(m['vb']), len(m['ib']), poff, len(m['pb']))
    D.save(dbin)
    D = g.DataFile(dbin)
    ents = {e['name']: e for e in D.entries()}
    for m in meshes:
        e = ents[m['name'].upper()]
        assert e['poff'] == e['voff'] + e['vsz'] + e['isz'], 'the position stream must follow the indices directly'
        assert e['vsz'] == len(m['vb']) and e['isz'] == len(m['ib']) and e['psz'] == len(m['pb'])
        assert bytes(D.buf[e['voff']:e['voff'] + e['vsz']]) == m['vb'] and bytes(D.buf[e['poff']:e['poff'] + e['psz']]) == m['pb']
        m['voff'], m['poff'] = e['voff'], e['poff']

    # 2. the geometry
    gt = ET.parse(os.environ['PART_GEOMETRY']); gr = gt.getroot()
    one(gr, 'VertexCount').set('value', str(vcur)); one(gr, 'IndexCount').set('value', str(icur))
    jodi_sk = json.load(open(os.environ['SKEL_JODI']))
    jodi = {j['index']: np.array(j['bind']) for j in jodi_sk}
    loc = g.local_bind(sk, jodi_sk)                      # BindTranslate / Rotate / Scale are local (to the parent bone)
    for jb in one(gr, 'JointBindings'):
        i = int(jb.get('_index'))
        if i not in jodi:
            continue
        for k, x in enumerate(np.linalg.inv(jodi[i]).T.flatten()):
            one(jb, 'InvBindMatrix')[k].set('value', f'{x:.9g}')
        q, sc, t = loc[i]
        for k, x in enumerate(t): one(jb, 'BindTranslate')[k].set('value', f'{x:.9g}')
        for k, x in enumerate(q): one(jb, 'BindRotate')[k].set('value', f'{x:.9g}')
        for k, x in enumerate(sc): one(jb, 'BindScale')[k].set('value', f'{x:.9g}')
    set_list(gr, 'SkinMatrixLayout', skin_layout)
    set_list(gr, 'MeshVertRStart', [m['vstart'] for m in meshes])
    set_list(gr, 'MeshVertREnd', [m['vstart'] + m['nv'] - 1 for m in meshes])
    hull, hst, hed = [], [], []
    for m in meshes:
        lo, hi = m['lo'], m['hi']
        hst.append(len(hull))
        hull += [[x, y, z, 1.0] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
        hed.append(len(hull))
    set_list(gr, 'BoundHullVertSt', hst); set_list(gr, 'BoundHullVertEd', hed)
    set_list(gr, 'MeshBaseSkinMat', [m['skin0'] for m in meshes])
    set_vec4_list(gr, 'MeshAABBMin', [[*m['lo'], 1.0] for m in meshes])
    set_vec4_list(gr, 'MeshAABBMax', [[*m['hi'], 1.0] for m in meshes])
    set_vec4_list(gr, 'BoundHullVerts', hull)
    set_list(gr, 'ProcGenParentId', [-1] + [0] * len(meshes))
    set_list(gr, 'ProcGenNodeNames', [GROUP.upper()] + [m['name'].upper() for m in meshes])
    meta = one(gr, 'StreamMetaDataArray')
    tmpl = copy.deepcopy(meta[0])
    for c in list(meta):
        meta.remove(c)
    for i, m in enumerate(meshes):
        e = copy.deepcopy(tmpl); e.set('_index', str(i))
        for k, val in (('IdString', m['name'].upper()), ('Hash', m['hash']), ('VertexDataSize', len(m['vb'])),
                       ('VertexDataOffset', m['voff']), ('VertexPositionDataSize', len(m['pb'])),
                       ('VertexPositionDataOffset', m['poff']), ('IndexDataSize', len(m['ib'])),
                       ('IndexDataOffset', len(m['vb'])), ('DoubleBufferGeometry', 'false')):
            one(e, k).set('value', str(val))
        meta.append(e)
    gpath = os.path.join(work, 'jodi.geometry.MXML')
    gt.write(gpath, encoding='utf-8', xml_declaration=True)
    mbc(gpath)

    # 3. the scene: keep the template's skeleton, drop its locators / lights / references and meshes, hang our meshes
    # below the group
    st = ET.parse(os.environ['PART_SCENE']); sr = st.getroot()
    print('PART scene joints on Jodi:', g.set_scene_joints(sr, sk, jodi_sk))
    one(sr, 'Name').set('value', GAME)
    one(sr, 'NameHash').set('value', str(g.name_hash(GAME)))
    for a in one(sr, 'Attributes'):
        if one(a, 'Name').get('value') == 'GEOMETRY':
            one(a, 'Value').set('value', GAME + '.GEOMETRY.MBIN')
    mesh_tmpl = group = None

    def prune(node):
        nonlocal mesh_tmpl, group
        kids = one(node, 'Children') if any(c.get('name') == 'Children' for c in node) else None
        if kids is None:
            return
        for c in list(kids):
            typ = one(c, 'Type').get('value')
            if typ == 'MESH' and mesh_tmpl is None:
                mesh_tmpl = copy.deepcopy(c)
            if typ == 'LOCATOR' and one(c, 'Name').get('value').startswith('_Head') and group is None:
                group = c
                for cc in list(one(c, 'Children')):
                    if mesh_tmpl is None and one(cc, 'Type').get('value') == 'MESH':
                        mesh_tmpl = copy.deepcopy(cc)
                    one(c, 'Children').remove(cc)
                continue
            if typ != 'JOINT':
                kids.remove(c); continue
            prune(c)
    prune(sr)
    assert mesh_tmpl is not None and group is not None
    one(group, 'Name').set('value', GROUP)
    one(group, 'NameHash').set('value', str(g.name_hash(GROUP)))
    for c in list(one(mesh_tmpl, 'Children')):
        one(mesh_tmpl, 'Children').remove(c)
    for i, m in enumerate(meshes):
        e = copy.deepcopy(mesh_tmpl); e.set('_index', str(i))
        one(e, 'Name').set('value', m['name'])
        one(e, 'NameHash').set('value', str(m['hash']))
        attrs = {one(a, 'Name').get('value'): one(a, 'Value') for a in one(e, 'Attributes')}
        vals = {'BATCHSTARTPHYSI': m['istart'], 'VERTRSTARTPHYSI': m['vstart'],
                'VERTRENDPHYSICS': m['vstart'] + m['nv'] - 1, 'BATCHSTARTGRAPH': 0, 'BATCHCOUNT': m['ni'],
                'VERTRSTARTGRAPH': 0, 'VERTRENDGRAPHIC': m['nv'] - 1, 'FIRSTSKINMAT': m['skin0'],
                'LASTSKINMAT': m['skin0'] + len(m['js']), 'LODLEVEL': 0, 'BOUNDHULLST': hst[i], 'BOUNDHULLED': hed[i],
                'HASH': m['hash'], 'MATERIAL': m['material'].replace('/', '\\'), 'MESHLINK': m['name'] + 'Shape'}
        for ax, k in zip('XYZ', range(3)):
            vals['AABBMIN' + ax] = f"{m['lo'][k]:.6f}"; vals['AABBMAX' + ax] = f"{m['hi'][k]:.6f}"
        for k, val in vals.items():
            attrs[k].set('value', str(val))
        one(group, 'Children').append(e)
    spath = os.path.join(work, 'jodi.scene.MXML')
    st.write(spath, encoding='utf-8', xml_declaration=True)
    mbc(spath)

    # 4. a descriptor file of our own as the equipment parts have one (headatlas: type _HEAD_, the only choice
    # _HEAD_ATLAS = the name of the inner group, also the top entry of ProcGenNodeNames).
    dt = ET.parse(os.environ['PART_DESCRIPTOR']); dr = dt.getroot()
    lst = one(dr, 'List')[0]
    one(lst, 'TypeId').set('value', DTYPE)
    dd = one(lst, 'Descriptors')[0]
    dd.set('_id', GROUP.upper()); one(dd, 'Id').set('value', GROUP.upper()); one(dd, 'Name').set('value', GROUP)
    for c in list(one(dd, 'ReferencePaths')):
        one(dd, 'ReferencePaths').remove(c)
    dpath2 = os.path.join(work, 'jodi.descriptor.MXML')
    dt.write(dpath2, encoding='utf-8', xml_declaration=True)
    mbc(dpath2)
    out = os.path.join(MOD, REL); os.makedirs(out, exist_ok=True)
    shutil.copy(os.path.join(work, 'jodi.descriptor.MBIN'), os.path.join(out, 'jodi.descriptor.mbin'))
    shutil.copy(os.path.join(work, 'jodi.scene.MBIN'), os.path.join(out, 'jodi.scene.mbin'))
    shutil.copy(os.path.join(work, 'jodi.geometry.MBIN.PC'), os.path.join(out, 'jodi.geometry.mbin.pc'))
    shutil.copy(dbin, os.path.join(out, 'jodi.geometry.data.mbin.pc'))
    # round trip: geometry and scene can be read again
    for f in ('jodi.geometry.mbin.pc', 'jodi.scene.mbin'):
        chk = os.path.join(work, 'chk'); os.makedirs(chk, exist_ok=True)
        shutil.copy(os.path.join(out, f), os.path.join(chk, f)); mbc(os.path.join(chk, f))
    shutil.rmtree(work)
    print(f'PART {len(meshes)} meshes, {vcur} vertices, {icur} indices, {len(skin_layout)} skin slots -> {out}')


main()
