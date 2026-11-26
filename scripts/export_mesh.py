"""Write Jodi's mesh from the fit .blend (fit_jodi.py) as a NumPy archive in NMS axes. Blender, headless:

  blender -b --factory-startup <fit.blend> --python scripts/export_mesh.py -- <out.npz> [materials.json]

Per corner (loop) of a triangle: position, corner normal, UV (V flipped as DirectX / NMS want it), 4 bones + weights.
Equal corners become one vertex. Axes Blender -> NMS: (x, y, z) -> (-x, z, y).
Output: P N UV (k x 3 / k x 3 / k x 2), J W (k x 4, J = index into `joints`), tris (m x 3, counter-clockwise around
N), mat (m, material index), joints (names), materials (names).
materials.json (tka_textures.py) tells which materials are skin and which are clothes; with it, skin under clothes
is left out (COVER) - without it nothing is removed.
"""
import json
import sys

import bpy
import numpy as np

for _stream in (sys.stdout, sys.stderr):          # names of mod assets can be in any script
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')

args = sys.argv[sys.argv.index('--') + 1:]
out = args[0]
MATS = json.load(open(args[1])) if len(args) > 1 else {}
obj = bpy.data.objects['Jodi']
me = obj.data
me.calc_loop_triangles()
M = np.array(obj.matrix_world)
B2N = np.array([[-1, 0, 0], [0, 0, 1], [0, 1, 0]], float)

nv = len(me.vertices)
co = np.empty(nv * 3); me.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
co = co @ M[:3, :3].T + M[:3, 3]
nl = len(me.loops)
lv = np.empty(nl, int); me.loops.foreach_get('vertex_index', lv)
cn = np.empty(nl * 3); me.corner_normals.foreach_get('vector', cn); cn = cn.reshape(-1, 3) @ M[:3, :3].T
uvl = me.uv_layers.active
uv = np.empty(nl * 2); uvl.data.foreach_get('uv', uv); uv = uv.reshape(-1, 2)

joints = [g.name for g in obj.vertex_groups]
VJ = np.zeros((nv, 4), int); VW = np.zeros((nv, 4))
for v in me.vertices:
    ws = sorted(((e.group, e.weight) for e in v.groups if e.weight > 1e-4), key=lambda x: -x[1])[:4]
    tot = sum(w for _, w in ws) or 1
    for k, (gi, w) in enumerate(ws):
        VJ[v.index, k] = gi; VW[v.index, k] = w / tot

nt = len(me.loop_triangles)
tl = np.empty(nt * 3, int); me.loop_triangles.foreach_get('loops', tl); tl = tl.reshape(-1, 3)
tm = np.empty(nt, int); me.loop_triangles.foreach_get('material_index', tm)

# Sides turned inside out: TKA draws clothes two-sided, and a right shoe can be a mirrored copy whose faces and
# normals point inwards. Per material: compare the triangles on one side with their mirror image on the other; if one
# side is almost completely reversed, flip the side whose normals point towards its own centre on average (swap the
# winding, reverse the corner normals).
from mathutils.kdtree import KDTree
lt_v = np.empty(nt * 3, int); me.loop_triangles.foreach_get('vertices', lt_v); lt_v = lt_v.reshape(-1, 3)
tc = co[lt_v].mean(1); tn = np.cross(co[lt_v[:, 1]] - co[lt_v[:, 0]], co[lt_v[:, 2]] - co[lt_v[:, 0]])
tn /= np.maximum(np.linalg.norm(tn, axis=1, keepdims=True), 1e-12)
for k in np.unique(tm):
    sel = np.where(tm == k)[0]
    L = sel[tc[sel, 0] > 0]; R = sel[tc[sel, 0] < 0]
    if len(L) < 20 or len(R) < 20:
        continue
    kd = KDTree(len(L))
    for i, j in enumerate(L): kd.insert(tc[j], i)
    kd.balance()
    bad = n_ = 0
    for j in R:
        q = tc[j].copy(); q[0] = -q[0]
        _, i, d = kd.find(q)
        if d < 0.003:
            n_ += 1; nl = tn[L[i]].copy(); nl[0] = -nl[0]; bad += (nl @ tn[j]) < 0
    if n_ < 0.9 * len(R) or bad < 0.9 * n_:
        continue
    for side in (L, R):
        if ((tc[side] - tc[side].mean(0)) * tn[side]).sum(1).mean() < 0:      # points inwards
            tl[side] = tl[side][:, [0, 2, 1]]
            cn[np.unique(tl[side])] *= -1
            lt_v[side] = lt_v[side][:, [0, 2, 1]]
            print(f'EXPORT flipped: {me.materials[k].name} {"+x side" if side is L else "-x side"} ({len(side)} triangles)')

# Remove skin under clothes: a skin triangle above which clothes lie within COVER along the face normal, at all three
# corners (moved towards the centre) and at the centre, is not written. Otherwise the skin pokes through tight pieces
# when she moves (seen in the game: the foot through the upper of the shoe).
COVER = 0.03
mnames = [m.name if m else '' for m in me.materials]
skin_mi = [i for i, n in enumerate(mnames) if (MATS.get(n) or {}).get('skin')]
if skin_mi:
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    drawn = lambda r: r.get('kind') == 'cloth' and not r.get('hidden') and r.get('blend') != 'translucent'
    cloth = [i for i, n in enumerate(mnames) if drawn(MATS.get(n) or {})]
    csel = np.isin(tm, cloth)
    bvh = BVHTree.FromPolygons([tuple(c) for c in co], lt_v[csel].tolist())
    cut = np.zeros(nt, bool)
    for i in np.where(np.isin(tm, skin_mi))[0]:
        pts = co[lt_v[i]]; c = pts.mean(0)
        n = np.cross(pts[1] - pts[0], pts[2] - pts[0]); ln = np.linalg.norm(n)
        if ln < 1e-12:
            continue
        n = Vector(n / ln)
        if all(bvh.ray_cast(Vector(q) + n * 1e-4, n, COVER)[0] is not None for q in list(pts * 0.7 + c * 0.3) + [c]):
            cut[i] = True
    tl, tm = tl[~cut], tm[~cut]
    print(f'EXPORT skin under clothes removed: {int(cut.sum())} triangles')

# Merge corners: same vertex, same UV; normals that differ only by rounding noise (Blender stores custom corner normals
# compressed) count as equal (their mean), real edges (more than ~11 degrees apart) stay separate.
gkey = np.concatenate([lv[:, None], np.round(uv * 4096)], 1).astype(np.int64)
_, gid = np.unique(gkey, axis=0, return_inverse=True); gid = gid.reshape(-1)
gm = np.zeros((gid.max() + 1, 3)); np.add.at(gm, gid, cn)
gm /= np.maximum(np.linalg.norm(gm, axis=1, keepdims=True), 1e-12)
hard = (cn * gm[gid]).sum(1) < 0.98
sub = np.where(hard[:, None], np.round(cn * 64), -1000).astype(np.int64)
key = np.concatenate([gid[:, None], sub], 1)
uk, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
inv = inv.reshape(-1)
L = first
P = co[lv[L]] @ B2N.T
nm = np.zeros((len(uk), 3)); np.add.at(nm, inv, cn)
N = nm @ B2N.T
N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
UV = np.stack([uv[L, 0], 1 - uv[L, 1]], 1)
tris = inv[tl]
# the change of axes is a real rotation: the winding stays (Blender: counter-clockwise around the normal)
np.savez_compressed(out, P=P, N=N, UV=UV, J=VJ[lv[L]], W=VW[lv[L]], tris=tris, mat=tm,
                    joints=np.array(joints), materials=np.array([m.name if m else '' for m in me.materials]))
print(f'EXPORT verts {len(P)} tris {len(tris)} joints {len(joints)} materials {[m.name for m in me.materials if m]}')
