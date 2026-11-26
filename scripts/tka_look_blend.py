"""The export of tka_look.py as a .blend with the armature "jodi" and one mesh "Jodi" (the input of fit_jodi.py).

  blender -b --factory-startup --python scripts/tka_look_blend.py -- <look folder> <out.blend> [render prefix]

Axes: UE (cm, Z up) -> Blender (m) by (x, -y, z) / 100 (Jodi faces -Y).
Bones: head = posed component position, bone Y = UE X (along the bone), length up to the first child.
Materials: one per (part, slot), named "<part>#<slot>", built from materials.json when tka_textures.py has run
(else the parts are only tinted, for a geometry check).
With a render prefix: <prefix>_front/_side/_back/_face.png, to compare with the look in the game.
"""
import json
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

for _stream in (sys.stdout, sys.stderr):          # names of mod assets can be in any script
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')

argv = sys.argv[sys.argv.index('--') + 1:]
SRC, OUT = argv[:2]
RENDER = argv[2] if len(argv) > 2 else None
C = np.diag([1.0, -1.0, 1.0])

bpy.ops.wm.read_factory_settings(use_empty=True)
look = json.load(open(os.path.join(SRC, 'look.json')))
sk = look['skeleton']
names, parents = sk['names'], sk['parents']
comp = [np.array(m) for m in sk['comp']]

arm_data = bpy.data.armatures.new('jodi'); arm = bpy.data.objects.new('jodi', arm_data)
bpy.context.scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
heads = []
for m in comp:
    heads.append(C @ m[:, 3] / 100.0)
children = {i: [k for k, p in enumerate(parents) if p == i and k != i] for i in range(len(names))}
for i, n in enumerate(names):
    R = C @ comp[i][:, :3] @ C
    R = R / np.linalg.norm(R, axis=0, keepdims=True)
    yb, zb = R[:, 0], R[:, 2]
    xb = np.cross(yb, zb)
    kids = [heads[k] for k in children[i] if np.linalg.norm(heads[k] - heads[i]) > 1e-3]
    length = max(min((np.linalg.norm(k - heads[i]) for k in kids), default=0.05), 0.01)
    eb = arm_data.edit_bones.new(n)
    M = Matrix(((xb[0], yb[0], zb[0], heads[i][0]), (xb[1], yb[1], zb[1], heads[i][1]),
                (xb[2], yb[2], zb[2], heads[i][2]), (0, 0, 0, 1)))
    eb.head = Vector(heads[i]); eb.tail = Vector(heads[i] + yb * length)
    eb.matrix = M
    eb.length = length
for i, n in enumerate(names):
    p = parents[i]
    if 0 <= p < len(names) and p != i:
        arm_data.edit_bones[n].parent = arm_data.edit_bones[names[p]]
bpy.ops.object.mode_set(mode='OBJECT')

Ps, Ns, UVs, Js, Ws, Ts, Ms = [], [], [], [], [], [], []
mat_names = []
bases = []
off = 0
for part in look['parts']:
    d = np.load(os.path.join(SRC, 'parts', part['file']))
    base = len(mat_names); bases.append(base)
    short = os.path.basename(part['label'])
    mat_names += [f"{short}#{k}" for k in range(len(part['slots']) or 1)]
    Ps.append(d['P']); Ns.append(d['N']); UVs.append(d['UV']); Js.append(d['J']); Ws.append(d['W'])
    Ts.append(d['tris'] + off); Ms.append(d['sec'] + base)
    off += len(d['P'])
MATS = json.load(open(os.path.join(SRC, 'materials.json'))) if os.path.exists(os.path.join(SRC, 'materials.json')) else {}


def load_pixels(f):
    im = bpy.data.images.load(os.path.join(SRC, 'tex', f), check_existing=True)
    a = np.empty(im.size[0] * im.size[1] * 4, np.float32); im.pixels.foreach_get(a)
    return a.reshape(im.size[1], im.size[0], 4)          # row 0 = bottom (Blender)


# BodyMask: the game does not draw body pixels whose MaskTex exceeds MaskThreshold in one channel (the skin shader
# discards them); here per triangle, tested at the three corners and the centre, removed only when all four are discarded.
for pi, part in enumerate(look['parts']):
    if part['kind'] != 'body':
        continue
    short = os.path.basename(part['label'])
    for k in range(len(part['slots'])):
        m = MATS.get(f'{short}#{k}', {})
        if not m.get('mask_tex') or not m.get('mask_threshold'):
            continue
        px = load_pixels(m['mask_tex']); H, Wd = px.shape[:2]
        thr = np.array(m['mask_threshold'])
        t = Ts[pi] - sum(len(x) for x in Ps[:pi]); uvp = UVs[pi]
        pts = [uvp[t[:, 0]], uvp[t[:, 1]], uvp[t[:, 2]], uvp[t].mean(1)]
        gone = np.ones(len(t), bool)
        for q in pts:
            x = np.clip((q[:, 0] % 1 * Wd).astype(int), 0, Wd - 1); y = np.clip(((1 - q[:, 1] % 1) * H).astype(int), 0, H - 1)
            gone &= (px[y, x] > thr).any(1)
        gone &= Ms[pi] - bases[pi] == k
        Ts[pi] = Ts[pi][~gone]; Ms[pi] = Ms[pi][~gone]
        print('BLEND BodyMask', f'{short}#{k}', 'removed', int(gone.sum()), 'triangles')
P = np.concatenate(Ps) @ C / 100.0
N = np.concatenate(Ns) @ C
UV = np.concatenate(UVs); T = np.concatenate(Ts); MI = np.concatenate(Ms)
k = max(j.shape[1] for j in Js)
J = np.concatenate([np.pad(j, ((0, 0), (0, k - j.shape[1]))) for j in Js])
W = np.concatenate([np.pad(w, ((0, 0), (0, k - w.shape[1]))) for w in Ws])

me = bpy.data.meshes.new('Jodi')
me.from_pydata(P.tolist(), [], T.tolist())
me.polygons.foreach_set('material_index', MI.astype(np.int32))
uvl = me.uv_layers.new(name='UVMap')
loops = T.reshape(-1)
uv = UV[loops].copy(); uv[:, 1] = 1.0 - uv[:, 1]
uvl.data.foreach_set('uv', uv.reshape(-1))
me.normals_split_custom_set([tuple(N[i]) for i in loops])
def make_material(n):
    m = bpy.data.materials.get(n) or bpy.data.materials.new(n)
    d = MATS.get(n)
    if not d:
        return m
    m.use_nodes = True
    nt = m.node_tree; bs = nt.nodes['Principled BSDF']
    col = list(d.get('base_color') or [0.6, 0.6, 0.6])[:3]
    bs.inputs['Roughness'].default_value = float(d.get('roughness', 0.8))
    bs.inputs['Metallic'].default_value = float(d.get('metallic', 0.0))
    if d.get('base_tex'):
        it = nt.nodes.new('ShaderNodeTexImage')
        it.image = bpy.data.images.load(os.path.join(SRC, 'tex', d['base_tex']), check_existing=True)
        mix = nt.nodes.new('ShaderNodeMix'); mix.data_type = 'RGBA'; mix.blend_type = 'MULTIPLY'
        mix.inputs['Factor'].default_value = 1.0
        nt.links.new(it.outputs['Color'], mix.inputs['A']); mix.inputs['B'].default_value = (*col, 1)
        nt.links.new(mix.outputs['Result'], bs.inputs['Base Color'])
        if d.get('blend') in ('masked', 'translucent') and not d.get('opacity_tex'):
            nt.links.new(it.outputs['Alpha'], bs.inputs['Alpha'])
    else:
        bs.inputs['Base Color'].default_value = (*col, 1)
    if d.get('opacity_tex'):
        ot = nt.nodes.new('ShaderNodeTexImage')
        ot.image = bpy.data.images.load(os.path.join(SRC, 'tex', d['opacity_tex']), check_existing=True)
        ot.image.colorspace_settings.name = 'Non-Color'
        nt.links.new(ot.outputs['Color'], bs.inputs['Alpha'])
    if d.get('normal_tex'):
        nt_ = nt.nodes.new('ShaderNodeTexImage')
        nt_.image = bpy.data.images.load(os.path.join(SRC, 'tex', d['normal_tex']), check_existing=True)
        nt_.image.colorspace_settings.name = 'Non-Color'
        nm = nt.nodes.new('ShaderNodeNormalMap')
        nt.links.new(nt_.outputs['Color'], nm.inputs['Color']); nt.links.new(nm.outputs['Normal'], bs.inputs['Normal'])
    if d.get('orm_tex'):                                   # ShaderClothes: G roughness, B metallic
        ot = nt.nodes.new('ShaderNodeTexImage')
        ot.image = bpy.data.images.load(os.path.join(SRC, 'tex', d['orm_tex']), check_existing=True)
        ot.image.colorspace_settings.name = 'Non-Color'
        sp = nt.nodes.new('ShaderNodeSeparateColor'); nt.links.new(ot.outputs['Color'], sp.inputs['Color'])
        nt.links.new(sp.outputs['Green'], bs.inputs['Roughness']); nt.links.new(sp.outputs['Blue'], bs.inputs['Metallic'])
    if d.get('blend') == 'translucent' and not d.get('base_tex'):
        bs.inputs['Alpha'].default_value = 0.0
    m.diffuse_color = (*col, 1)
    return m


for n in mat_names:
    me.materials.append(make_material(n))
body = bpy.data.objects.new('Jodi', me)
bpy.context.scene.collection.objects.link(body)
groups = [body.vertex_groups.new(name=n) for n in names]
for c in range(k):
    for b in np.unique(J[:, c]):
        sel = np.where((J[:, c] == b) & (W[:, c] > 0))[0]
        for v, w in zip(sel.tolist(), W[sel, c].tolist()):
            groups[b].add([v], w, 'ADD')
body.parent = arm
mod = body.modifiers.new('arm', 'ARMATURE'); mod.object = arm
print('BLEND bones', len(names), 'vertices', len(P), 'triangles', len(T), 'materials', len(mat_names),
      'height', P[:, 2].max() - P[:, 2].min(), 'zmin', P[:, 2].min())
bpy.ops.wm.save_as_mainfile(filepath=OUT)

if RENDER:
    sc = bpy.context.scene
    sc.render.resolution_x, sc.render.resolution_y = 700, 1000
    world = bpy.data.worlds.new('w'); sc.world = world; world.color = (0.18, 0.18, 0.2)
    if MATS:
        sc.render.engine = 'BLENDER_EEVEE'
        world.use_nodes = True
        world.node_tree.nodes['Background'].inputs['Color'].default_value = (0.5, 0.5, 0.55, 1)
        sun = bpy.data.objects.new('sun', bpy.data.lights.new('sun', 'SUN')); sc.collection.objects.link(sun)
        sun.data.energy = 3.0; sun.rotation_euler = (math.radians(50), 0, math.radians(30))
    else:
        sc.render.engine = 'BLENDER_WORKBENCH'
        sc.display.shading.light = 'STUDIO'; sc.display.shading.color_type = 'MATERIAL'
        rng = np.random.default_rng(3)
        for m in me.materials:
            m.diffuse_color = (*rng.uniform(0.3, 0.95, 3), 1)
    cam_data = bpy.data.cameras.new('cam'); cam_data.type = 'ORTHO'; cam_data.ortho_scale = 2.0
    cam = bpy.data.objects.new('cam', cam_data); sc.collection.objects.link(cam); sc.camera = cam
    zc = (P[:, 2].max() + P[:, 2].min()) / 2
    for name, ang in (('front', 0), ('side', 90), ('back', 180)):
        a = math.radians(ang)
        cam.location = Vector((math.sin(a) * 5, -math.cos(a) * 5, zc))
        cam.rotation_euler = (math.radians(90), 0, a)
        sc.render.filepath = f'{RENDER}_{name}.png'
        bpy.ops.render.render(write_still=True)
    hi = names.index('head') if 'head' in names else None          # the face, close
    if hi is not None:
        h = heads[hi]
        cam_data.ortho_scale = 0.32
        cam.location = Vector((h[0], h[1] - 5, h[2] + 0.08)); cam.rotation_euler = (math.radians(90), 0, 0)
        sc.render.resolution_x = sc.render.resolution_y = 800
        sc.render.filepath = f'{RENDER}_face.png'
        bpy.ops.render.render(write_still=True)
