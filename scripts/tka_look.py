"""Export an AltUI look from the installed The Killing Antidote: body (the look's body mod or the game's), clothes and
hair, posed the way the game shows them standing, as raw data for Blender (tka_look_blend.py).

  PYTHONPATH=<this package's folder> python scripts/tka_look.py <look.json> <out folder>

look.json: one look of AltUI_Looks.sav as `gvas_props.py <save> "<name>"` prints it (a list with one look).

Read only (see tka_common.py). The output holds assets of the game and of mods: it belongs into the build folder and
must not be passed on.

Pose (UE component space, cm, Z up):
1. The game's animation blueprint Jodi_Anim: the feet turned for the heel of the shoe worn, Female_Morph_Breasts /
   Female_Morph_Waist with the look's values (fitting.pose.posed_locals, fitting.bodystate).
2. AltUI's ABP_BodyScale: net scales from the body mod's `Body_Scale` table times the look's sliders, per bone
   net(group) / net(parent group), multiplied onto the local scale (AltUI's bodyscale_groups, of which tkaread
   carries a copy).
3. Clothes and hair follow the body's bones of the same name (SetMasterPoseComponent, fitting.pose.clothes_matrices).
Morphs (nipple, breast adjust, face) are applied before skinning, in bind space.

Output: <out>/parts/<n>.npz (P, N, UV, J (indices into the joint skeleton), W, tris, sec (material slot per
triangle)) and <out>/look.json (parts, slots, material paths, skeleton with posed matrices, body state, make-up,
colours).
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tka_common import mount  # noqa: E402
from tkaread.converters import bodyscale_groups as bsg  # noqa: E402
from tkaread.fitting import bodystate, gamevalues, hair, items, makeup, pose, wardrobe  # noqa: E402
from tkaread.fitting.props import dump_bytes  # noqa: E402
from tkaread.fitting.sources import material_paths  # noqa: E402
from tkaread.formats import morphtarget, skelmesh  # noqa: E402

LOOK, OUT = sys.argv[1:3]

CLOTHES_TABLE = '/Game/Project/Clothes/ClothesTable'

# AltUI's face tab (AltUI assets/gen/face.py): the eight full-face expressions, every morph target the tab can set,
# and the keys that are no morph of their own (key -> (morph, factor)).
FACE_EXPRESSIONS = ['Face_Idle', 'Face_Focus', 'Face_Smile', 'Face_Pain', 'Face_Fright', 'Face_Tired',
                    'Face_Sufferring01', 'Face_Sufferring02']          # the game's spelling
FACE_MORPHS = FACE_EXPRESSIONS + ['Face_Eye2Left', 'Face_Eye2Right', 'Face_Eye2Up', 'Face_Eye2Down', 'Mouth_AH CDG KN',
                                  'Mouth_EE', 'Mouth_UU OO', 'Mouth_FV', 'Mouth_TH L', 'Mouth_BPM', 'Mouth_Zh Ch SH RI']
FACE_VIRTUAL = {'Mouth_Close': ('Mouth_AH CDG KN', -1.0)}
HELPER_MATERIALS = ('clothsim', 'clothsimulation', 'transparent')     # names of materials that draw nothing


def mod_tables(src, row):
    """The clothes tables a row can be in besides the game's: /Game/Mod/<pak>/Mod_ClothesTable* of every mod."""
    out = []
    for pk in src.paks:
        name = os.path.splitext(os.path.basename(pk.path))[0]
        for t in ('Mod_ClothesTable', 'Mod_ClothesTable1'):
            out.append('/Game/Mod/%s/%s' % (name, t))
    return out


def find_piece(src, types, row, cache):
    """The row `row` from the table mixed in last (mods after the game; the last one wins)."""
    hit = None
    for table in [CLOTHES_TABLE] + cache.setdefault('tables', [p for p in mod_tables(src, row) if src.exists(p)]):
        if table not in cache:
            facts = {'tables': {table: {'struct': 'ClothesStruct', 'rows': {}}}}
            cache[table] = {i['row'].lower(): i for i in items.list_items(facts, src, types)}
        hit = cache[table].get(row.lower(), hit)
    return hit


def body_scale_table(src, body):
    """{group: [x, y, z]} of the row Default of /Game/Mod/<body>/Body_Scale (0,0,0 -> 1,1,1); {} without the table."""
    got = src.package('/Game/Mod/%s/Body_Scale' % body)
    if not got:
        return {}
    rows = next((e['rows'] for e in dump_bytes(got[0], got[1]).values() if 'rows' in e), {})
    row = rows.get('Default') or next(iter(rows.values()), {})
    out = {}
    for k, v in row.items():
        g = k.split('_')[0]
        vec = [v.get(a, 0.0) for a in 'XYZ'] if isinstance(v, dict) else list(v)
        out[g] = [1.0, 1.0, 1.0] if not any(vec) else [float(x) for x in vec]
    return out


def bone_scales(defaults, factors):
    """{bone: local scale factor [x, y, z]} as AltUI's Apply Body Scales computes them."""
    f = list(factors) + bsg.NEUTRAL[len(factors):]
    group_factor = {}
    for i, (key, groups) in enumerate(bsg.SLIDERS):
        for gname in groups:
            group_factor[gname] = f[i]
    net = {}
    for gname, _bones, _mode in bsg.GROUPS:
        base = defaults.get(gname, [1.0, 1.0, 1.0])
        w = bsg.AXES[gname]
        fac = group_factor.get(gname, 1.0)
        net[gname] = [base[a] * (1 + w[a] * (fac - 1)) for a in range(3)]
    out = {}
    for gname, bones, _mode in bsg.GROUPS:
        par = bsg.PARENT_GROUP.get(gname)
        node = [net[gname][a] / (net[par][a] if par else 1.0) for a in range(3)]
        for b in bones:
            out[b] = node
    return out


def face_weights(look):
    """Morph weights of the face as AltUI's Apply Face sets them: the eight expressions are scaled together to a sum
    of 1 when they exceed it and FaceAdd is off; the virtual key Mouth_Close is subtracted from `Mouth_AH CDG KN`
    (set as soon as one of the two is fixed). Without this the mouth stays open under most expressions."""
    vals = {k: float(v) for k, v in (look.get('Face') or {}).items()}
    out = {m: v for m, v in vals.items() if m in FACE_MORPHS}
    total = sum(vals.get(e, 0.0) for e in FACE_EXPRESSIONS)
    if total > 1 and not look.get('FaceAdd'):
        for e in FACE_EXPRESSIONS:
            if e in out:
                out[e] /= total
    for key, (morph, factor) in FACE_VIRTUAL.items():
        if key in vals or morph in vals:
            out[morph] = vals.get(morph, 0.0) + factor * vals.get(key, 0.0)
    return out


def not_applied(look):
    """Settings of the look this export does not reproduce (reported, so nobody searches for them in the result)."""
    out = []
    extra = (look.get('Scales') or [])[len(bsg.SLIDERS):]
    if any(abs(v) > 1e-6 and abs(v - 1) > 1e-6 for v in extra):
        out.append('body sliders beyond the %d known ones (e.g. leg spacing): %s' % (len(bsg.SLIDERS), extra))
    if look.get('SlotMats'):
        out.append('material overrides per slot (SlotMats): %s' % sorted(look['SlotMats']))
    if look.get('OilOn'):
        out.append('oil')
    mut = look.get('Mutation') or {}
    if any(mut.get(k) for k in ('Color', 'Glow', 'Veins', 'Eyes', 'Story')):
        out.append('mutation: %s' % {k: v for k, v in mut.items() if v and k != 'Skin'})
    return out


def unpack_normals(mesh):
    """TangentZ per vertex (UE: two packed vectors per vertex, X and Z)."""
    n = mesh.vertices
    if mesh.high_precision_tangents:
        a = np.frombuffer(mesh.tangents, '<i2', 8 * n).reshape(n, 8)[:, 4:7] / 32767.0
    else:
        a = np.frombuffer(mesh.tangents, 'i1', 8 * n).reshape(n, 8)[:, 4:7] / 127.0      # PF_R8G8B8A8_SNORM
    return a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-9)


def mesh_arrays(mesh):
    n = mesh.vertices
    P = np.frombuffer(mesh.positions, '<f4', 3 * n).reshape(n, 3).astype(np.float64)
    N = unpack_normals(mesh)
    w = 8 if mesh.full_precision_uvs else 4
    stride = mesh.uv_channels * w
    raw = np.frombuffer(mesh.uvs, 'u1', stride * n).reshape(n, stride)[:, :w].copy()
    UV = (raw.view('<f4') if mesh.full_precision_uvs else raw.view('<f2')).astype(np.float64).reshape(n, 2)
    k = mesh.influences
    bi = np.frombuffer(mesh.bone_indices, 'u1', n * k).reshape(n, k).astype(np.int64)
    bw = np.frombuffer(mesh.bone_weights, 'u1', n * k).reshape(n, k).astype(np.float64) / 255.0
    J = np.zeros_like(bi)
    idx = np.frombuffer(mesh.indices, '<u2' if mesh.index_size == 2 else '<u4').astype(np.int64)
    tris, sec = [], []
    for s in mesh.sections:
        table = np.array([s.bone_map[i] if i < len(s.bone_map) else 0 for i in range(256)])
        J[s.base_vertex:s.base_vertex + s.vertices] = table[bi[s.base_vertex:s.base_vertex + s.vertices]]
        if s.disabled:
            continue
        t = idx[s.first_index:s.first_index + 3 * s.triangles].reshape(-1, 3)
        tris.append(t); sec.append(np.full(len(t), s.material))
    return P, N, UV, J, bw, np.concatenate(tris), np.concatenate(sec)


def apply_morphs(mesh, P, N, weights):
    morphs = {m.name: m for m in morphtarget.read_package(mesh.package)}
    used = {}
    for name, w in weights.items():
        m = morphs.get(name)
        if m is None or abs(w) <= 1e-8 or not m.count:
            continue
        d = np.frombuffer(m.deltas, np.dtype([('p', '<f4', 3), ('n', '<f4', 3), ('v', '<u4')]), m.count)
        ok = d['v'] < len(P)
        np.add.at(P, d['v'][ok], w * d['p'][ok]); np.add.at(N, d['v'][ok], w * d['n'][ok])
        used[name] = w
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9)
    return sorted(morphs), used


def m34(m):
    return np.vstack([np.array(m, float), [0, 0, 0, 1]])


def skin(P, N, J, W, mats):
    M = np.array([m34(m) for m in mats])                  # bones x 4 x 4
    A = np.einsum('vk,vkij->vij', W, M[J])                # vertex matrix (linear blend skinning, as the GPU does)
    Pp = np.einsum('vij,vj->vi', A[:, :3, :3], P) + A[:, :3, 3]
    Nn = np.einsum('vij,vj->vi', A[:, :3, :3], N)
    return Pp, Nn / np.maximum(np.linalg.norm(Nn, axis=1, keepdims=True), 1e-9)


def main():
    look_all = json.load(open(LOOK, encoding='utf-8'))
    look = look_all[0]['Snap'] if isinstance(look_all, list) else look_all['Snap']
    gp, g = mount()
    src = g.full
    vals = gamevalues.read(src)
    got = src.package(items.TYPES)
    types = wardrobe.types_from_table(next((e['rows'] for e in dump_bytes(got[0], got[1]).values() if 'rows' in e), {}),
                                      vals['morph_types'])
    cache = {}
    worn = []
    for row in look['Worn']:
        it = find_piece(src, types, row, cache)
        print('LOOK piece', row, '->', it and it['mesh'], it and it['problems'])
        if it:
            worn.append(it)
        else:
            print('LOOK NOTE piece not found in any clothes table (its mod is not installed?):', row)
    for note in not_applied(look):
        print('LOOK NOTE not applied:', note)
    app = makeup.complete({'hairstyle': look['Hair'], 'hair_color': look['HairColor'], 'skin': look['Skin'],
                           'waist': look['Waist'], 'boobs': look['Boobs'], 'hip': look['Hip'],
                           'makeup': {k: v['List'] for k, v in look['Makeup'].items()}}, vals)
    ov = makeup.overrides(g, app, vals)
    hr = hair.resolve(g, app, {}, None, None, vals['hair_color'])
    state = bodystate.evaluate(worn, types, app, None, vals)
    shoes = [w for w in worn if (w['heel'] or [0])[0]]
    heel = pose.Heel(*shoes[-1]['heel']) if shoes else pose.Heel()
    print('LOOK heel', heel, 'body state', state['alphas'], state['body_morphs'])

    body_mod = look.get('Body') if look.get('Body') not in (None, '', 'None') else None     # 'None': the game's body
    body_path = '/Game/Mod/%s/Female' % body_mod if body_mod else items.JODI
    bgot = src.package(body_path)
    if not bgot:
        sys.exit('LOOK body not found: %s (the look\'s body mod is not installed?)' % body_path)
    body = skelmesh.read(bgot[0], bgot[1])
    skel = pose.Skeleton(body.bones, body.poses)
    local = pose.posed_locals(skel, heel, state['alphas'], values=vals)
    scales = bone_scales(body_scale_table(src, body_mod) if body_mod else {}, look.get('Scales') or [])
    for b, s in scales.items():
        i = skel.find(b)
        if i is not None:
            r, t, sc = local[i]
            local[i] = (r, t, tuple(sc[a] * s[a] for a in range(3)))
    cs = []
    for i, tr in enumerate(local):
        p = skel.parents[i]
        cs.append(pose.compose(tr, cs[p]) if 0 <= p < i else tr)
    body_cs = [pose.matrix(*t) for t in cs]
    print('LOOK scales', {k: [round(x, 3) for x in v] for k, v in scales.items() if v != [1.0, 1.0, 1.0]})

    # joint skeleton: the body's bones, then bones only a part has (physics, jewellery) below their parent
    names = list(skel.names); parents = list(skel.parents); comp = [np.array(m).tolist() for m in body_cs]
    os.makedirs(os.path.join(OUT, 'parts'), exist_ok=True)
    parts = []
    face = face_weights(look)
    print('LOOK face', {k: round(v, 3) for k, v in face.items()})

    def export(label, mesh, mats, morph_w, kind, materials, extra=None):
        P, N, UV, J, W, tris, sec = mesh_arrays(mesh)
        # invisible helper meshes: cloth simulation ("ClothSimulation" of the game, "Clothsim" of mods), hair helper
        # faces ("Transparent")
        hidden = [k for k, m in enumerate(materials) if m and os.path.basename(m).lower() in HELPER_MATERIALS]
        keep = ~np.isin(sec, hidden)
        tris, sec = tris[keep], sec[keep]
        all_morphs, used = apply_morphs(mesh, P, N, morph_w)
        Pp, Nn = skin(P, N, J, W, mats)
        # map the part's bones onto the joint skeleton
        gmap = []
        for bi, (bn, bp) in enumerate(mesh.bones):
            low = [n.lower() for n in names]
            if bn.lower() in low:
                gmap.append(low.index(bn.lower()))
            else:
                names.append(bn); parents.append(gmap[bp] if 0 <= bp < len(gmap) else 0)
                M = np.array(m34(mats[bi])) @ np.linalg.inv(m34(pose.Skeleton(mesh.bones, mesh.poses).bind_inverse()[bi]))
                comp.append(M[:3].tolist()); gmap.append(len(names) - 1)
        Jg = np.array(gmap)[J]
        f = '%02d.npz' % len(parts)
        np.savez_compressed(os.path.join(OUT, 'parts', f), P=Pp, N=Nn, UV=UV, J=Jg, W=W, tris=tris, sec=sec)
        parts.append(dict(label=label, kind=kind, file=f, slots=list(mesh.slot_names), materials=materials,
                          morphs_available=all_morphs, morphs_used=used, **(extra or {})))
        print(f'LOOK {kind:5s} {label:40s} verts {len(P):6d} tris {len(tris):6d} morphs {used}')

    body_morph = dict(face); body_morph.update(state['body_morphs'])
    body_mats = [pose.mat_mul(m, inv) for m, inv in zip(body_cs, skel.bind_inverse())]
    export(body_path, body, body_mats, body_morph, 'body', material_paths(body))
    for it in worn:
        mg = src.package(it['mesh'])
        mesh = skelmesh.read(mg[0], mg[1])
        sk = pose.Skeleton(mesh.bones, mesh.poses)
        mats = pose.clothes_matrices(sk, skel, heel, body_cs=body_cs)
        mw = dict(state['body_morphs']); mw.update(face); mw.update(state['own_morphs'].get(it['id'], {}))
        export(it['row'], mesh, mats, mw, 'cloth', it['materials'],
               dict(slot=it['slot'], color_slots=it['color_slots'], default_color=it['default_color'],
                    body_mask=it['body_mask'], row_id=it['id']))
    for mp in (hr['hair'] or {}).get('meshes', []):
        mg = src.package(mp)
        mesh = skelmesh.read(mg[0], mg[1])
        sk = pose.Skeleton(mesh.bones, mesh.poses)
        mats = pose.clothes_matrices(sk, skel, heel, body_cs=body_cs)
        export(mp, mesh, mats, dict(face), 'hair', material_paths(mesh))

    out = dict(look=look, heel=[heel.height_ratio, heel.thickness, heel.feet_additive], floor_z=vals['floor_z'],
               body_state=state, overrides=ov, hair=hr['hair'], skeleton=dict(names=names, parents=parents, comp=comp),
               bone_scales=scales, parts=parts)
    json.dump(out, open(os.path.join(OUT, 'look.json'), 'w'), indent=1, default=str)
    print('LOOK written', OUT, 'bones', len(names))


main()
