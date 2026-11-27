"""Put Jodi (the look .blend of tka_look_blend.py) onto the bind skeleton of the NMS player character. Blender, headless:

  blender -b --factory-startup --python scripts/fit_jodi.py -- <look.blend> <nms/skeleton.json> <out.blend> [scale|-] [skel_jodi.json]

Steps: load Jodi (metres), build the NMS skeleton as the armature "nms", scale Jodi uniformly, turn and stretch every
mapped bone by pose onto the NMS bone, apply the pose to the mesh, move the weights to the NMS names (bones without a
partner go to the nearest mapped ancestor), at most 4 influences.

With skel_jodi.json (the normal case): first an NMS skeleton with Jodi's bone lengths is made and written there, and
the fit goes onto that one - Jodi is then only turned, not stretched. Without it she is pulled onto the game's own
proportions (short trunk, wide shoulders: looks wrong, kept for comparison).

Axes: NMS (Y up, face -Z) -> Blender (Z up, face -Y like Jodi) by (x, y, z) -> (-x, z, y), a real rotation (no
mirroring). This puts the NMS "l_" bones on Jodi's right side; bones are mapped by where they are.
"""
import json
import os
import sys

import bpy
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index('--') + 1:]
BLEND, SKEL, OUT = argv[:3]
SCALE = float(argv[3]) if len(argv) > 3 and argv[3] != '-' else None
# optional: where to write a skeleton with Jodi's proportions (the fit then goes onto it instead of the NMS original)
PROPORTIONS = argv[4] if len(argv) > 4 else None

N2B = Matrix(((-1, 0, 0, 0), (0, 0, 1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))   # NMS -> Blender

# Jodi's bone -> NMS bone (by position: Jodi's right side = NMS "l_")
SIDE = {'r': 'l', 'l': 'r'}
MAP = {'pelvis': 'ROOTSHJnt', 'spine_01': 'spine_01SHJnt', 'spine_02': 'spine_02SHJnt', 'spine_03': 'spine_TopSHJnt',
       'neck_01': 'neck_01_01SHJnt', 'head': 'neck_01_02SHJnt'}
FINGER = {'pinky': '01', 'ring': '02', 'middle': '03', 'index': '04', 'thumb': '05'}
for s, n in SIDE.items():
    MAP |= {f'clavicle_{s}': f'{n}_arm_ClavicleSHJnt', f'upperarm_{s}': f'{n}_arm_ShoulderSHJnt',
            f'lowerarm_{s}': f'{n}_arm_ElbowSHJnt', f'hand_{s}': f'{n}_arm_WristSHJnt',
            f'thigh_{s}': f'{n}_leg_HipSHJnt', f'calf_{s}': f'{n}_leg_KneeSHJnt', f'foot_{s}': f'{n}_leg_AnkleSHJnt',
            f'ball_{s}': f'{n}_leg_BallSHJnt'}
    for f, i in FINGER.items():
        for k in (1, 2, 3):
            MAP[f'{f}_0{k}_{s}'] = f'{n}_hand_{i}_0{k}SHJnt'
MAP = {k: 'player01_' + v for k, v in MAP.items()}


def load_jodi(path):
    """The look .blend: armature "jodi", mesh "Jodi"."""
    bpy.ops.wm.open_mainfile(filepath=path)
    for o in [o for o in bpy.data.objects if o.type not in ('ARMATURE', 'MESH')]:
        bpy.data.objects.remove(o, do_unlink=True)
    arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
    body = next(o for o in bpy.data.objects if o.type == 'MESH' and o.find_armature() == arm)
    if arm.parent:
        mw = arm.matrix_world.copy(); arm.parent = None; arm.matrix_world = mw
    for o in [o for o in bpy.data.objects if o.type == 'EMPTY']:
        bpy.data.objects.remove(o, do_unlink=True)
    bpy.ops.object.select_all(action='DESELECT')
    for o in (arm, body): o.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    arm.name = 'jodi'; body.name = 'Jodi'
    return arm, body


def nms_armature(skel):
    data = bpy.data.armatures.new('nms'); obj = bpy.data.objects.new('nms', data)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode='EDIT')
    pos = {j['name']: (N2B @ Matrix(j['bind'])).to_translation() for j in skel}
    kids = {}
    for j in skel: kids.setdefault(j['parent'], []).append(j['name'])
    for j in skel:
        b = data.edit_bones.new(j['name']); b.head = pos[j['name']]
        ch = [pos[c] for c in kids.get(j['name'], []) if 'Aux' not in c]
        tail = sum(ch, Vector()) / len(ch) if ch else None
        if tail is None or (tail - b.head).length < 1e-3:
            tail = b.head + (b.head - pos.get(j['parent'], b.head - Vector((0, 0, 0.05)))).normalized() * 0.03
        b.tail = tail
    for j in skel:
        if j['parent'] and j['parent'] in data.edit_bones: data.edit_bones[j['name']].parent = data.edit_bones[j['parent']]
    bpy.ops.object.mode_set(mode='OBJECT')
    return obj, pos


# Offsets that take Jodi's real direction instead of the NMS one: the hip joints (width, height), the balls of the feet
# (her foot is shaped for heels; turned flat it deforms and the figure floats), spine, neck and head (her back bends
# ~15 degrees backwards at the top and ~7 in the neck; pulled onto the straight NMS spine the upper body tips forward
# and she looks stooped in the standing animation), the collar bones (where the shoulders sit).
REAL_DIR = ('thigh_', 'ball_', 'spine_', 'neck_', 'head', 'clavicle_')


def jodi_proportions(skel, arm):
    """The NMS skeleton with Jodi's bone lengths: directions and rotations stay (the animations still fit), only the
    length of each mapped bone's local offset becomes Jodi's (scaled) distance to her mapped parent bone. Result: a new
    list like skeleton.json (bind = world matrix in NMS axes)."""
    by = {j['name']: j for j in skel}
    inv_map = {v: k for k, v in MAP.items()}
    B2N = N2B.inverted()
    world = {}
    out = []
    for j in skel:   # skeleton.json lists parents before children
        n, p = j['name'], j['parent']
        bind = Matrix(j['bind'])
        if p not in by:
            world[n] = bind; out.append(dict(j, bind=[list(r) for r in bind])); continue
        L = Matrix(by[p]['bind']).inverted() @ bind
        t = L.to_translation()
        jb = inv_map.get(n)
        b = arm.data.bones.get(jb) if jb else None
        if b is not None and t.length > 1e-4:
            q = b.parent
            while q is not None and q.name not in MAP: q = q.parent
            if q is not None and MAP[q.name] == p:
                d = b.head_local - q.head_local
                if b.name.startswith(REAL_DIR):   # Jodi's real offset (Blender -> NMS, into the parent bone's frame)
                    L.translation = world[p].to_3x3().inverted() @ (B2N.to_3x3() @ d)
                else:
                    L.translation = t * (d.length / t.length)
                print(f'FIT prop {n[9:]:24s} {t.length:.3f} -> {L.to_translation().length:.3f}')
        world[n] = world[p] @ L
        out.append(dict(j, bind=[list(r) for r in world[n]]))
    return out


def main():
    skel = json.load(open(SKEL))
    arm, body = load_jodi(BLEND)
    rest = {b.name: (b.head_local.copy(), b.tail_local.copy()) for b in arm.data.bones}
    # uniform scale: the height of the pelvis (above the lowest point of the mesh) becomes the NMS one
    root_h = (N2B @ Matrix(next(j for j in skel if j['name'] == 'player01_ROOTSHJnt')['bind'])).to_translation().z
    zmin = min((body.matrix_world @ v.co).z for v in body.data.vertices)
    s = SCALE or root_h / (rest['pelvis'][0].z - zmin)
    arm.scale = (s, s, s); arm.location.z = -zmin * s
    bpy.context.view_layer.update()
    bpy.ops.object.select_all(action='DESELECT'); arm.select_set(True); body.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.transform_apply(location=True, rotation=False, scale=True)
    print(f'FIT scale {s:.4f}')
    if PROPORTIONS:
        skel = jodi_proportions(skel, arm)
        json.dump(skel, open(PROPORTIONS, 'w'), indent=1)
        # where a point of the look (Blender, metres) lands in the fit: scale * p + offset. The pelvis goes onto the
        # NMS root; the spine keeps Jodi's own directions, so this holds for her whole trunk (build_mod.py: jets).
        root = (N2B @ Matrix(next(j for j in skel if j['name'] == 'player01_ROOTSHJnt')['bind'])).to_translation()
        json.dump(dict(scale=s, offset=list(root - s * rest['pelvis'][0])),
                  open(os.path.join(os.path.dirname(PROPORTIONS), 'fit.json'), 'w'))
    nms, pos = nms_armature(skel)
    bpy.context.view_layer.objects.active = arm

    # pose: bone by bone from the root, turned and stretched onto the NMS bone
    bpy.context.view_layer.objects.active = arm
    # Jodi's bones do not point along the limbs (UE axes): put the tail of every mapped bone on the head of its
    # mapped child, so that Y = the limb's direction (changing the rest pose does not deform the mesh).
    bpy.ops.object.mode_set(mode='EDIT')
    eb = arm.data.edit_bones
    for b in eb:
        b.use_connect = False
    for b in eb:
        if b.name not in MAP: continue
        kids = [c for c in b.children if c.name in MAP]
        if kids:
            c = min(kids, key=lambda c: (c.head - b.tail).length) if len(kids) == 1 else \
                next((c for c in kids if c.name.startswith(('spine', 'neck', 'head', 'lowerarm', 'hand', 'calf',
                                                           'foot', 'ball', 'middle_01'))), None) or \
                min(kids, key=lambda c: (c.head - b.head).length)
            if (c.head - b.head).length > 1e-3: b.tail = c.head
        elif b.parent:
            d = (b.head - b.parent.head); b.tail = b.head + d.normalized() * max(0.02, min(d.length, 0.05))
    bpy.ops.object.mode_set(mode='OBJECT')
    for b in arm.data.bones:   # else stretched parents shear their children (which a pose cannot express)
        b.inherit_scale = 'NONE'
    bpy.ops.object.mode_set(mode='POSE')
    nms_kids = {}
    for j in skel: nms_kids.setdefault(j['parent'], []).append(j['name'])
    jodi_child_target = {}
    for jb, nb in MAP.items():
        b = arm.data.bones.get(jb)
        if not b: continue
        # target of the tail: the NMS bone of that mapped child of Jodi's which lies nearest to the bone's tail at rest
        kids = [c for c in b.children if c.name in MAP]
        if kids:
            c = min(kids, key=lambda c: (c.head_local - b.tail_local).length)
            jodi_child_target[jb] = pos[MAP[c.name]]
    order = [b for b in arm.data.bones if b.name in MAP]
    order.sort(key=lambda b: len(b.parent_recursive))
    for b in order:
        pb = arm.pose.bones[b.name]
        head = pos[MAP[b.name]]
        rest_dir = (b.tail_local - b.head_local)
        tgt = jodi_child_target.get(b.name)
        if tgt is not None and (tgt - head).length > 1e-4:
            tgt_dir = tgt - head
            rot = rest_dir.rotation_difference(tgt_dir).to_matrix().to_4x4()
            stretch = tgt_dir.length / rest_dir.length
        else:   # end bone: take the parent's direction along, keep the length
            par = b.parent
            if par and par.name in MAP:
                rot = arm.pose.bones[par.name].matrix.to_3x3().normalized().to_4x4() @ par.matrix_local.to_3x3().inverted().to_4x4()
            else:
                rot = Matrix.Identity(4)
            stretch = 1.0
        m = rot @ b.matrix_local.to_3x3().to_4x4()
        m = Matrix.Translation(head) @ m @ Matrix.Diagonal((1, stretch, 1, 1))
        pb.matrix = m
        bpy.context.view_layer.update()
    for b in order:   # check: do head and tail sit on the NMS bones?
        pb = arm.pose.bones[b.name]; tgt = jodi_child_target.get(b.name)
        eh = (pb.head - pos[MAP[b.name]]).length; et = (pb.tail - tgt).length if tgt is not None else 0
        if eh > 0.005 or et > 0.005:
            print(f'FIT off {b.name:14s} head {eh:.3f} tail {et:.3f}')
    bpy.ops.object.mode_set(mode='OBJECT')

    # apply the pose to the mesh
    bpy.context.view_layer.objects.active = body
    if body.data.shape_keys:   # bake morphs in with their current mix; the NMS figure has none
        print('FIT shape keys baked:', [k.name for k in body.data.shape_keys.key_blocks][:12])
        bpy.ops.object.shape_key_remove(all=True, apply_mix=True)
    mod = next(m for m in body.modifiers if m.type == 'ARMATURE')
    bpy.ops.object.modifier_apply(modifier=mod.name)

    # move the weights
    def target(name):
        b = arm.data.bones.get(name)
        while b is not None and b.name not in MAP: b = b.parent
        return MAP[b.name] if b else 'player01_ROOTSHJnt'
    acc = {}
    groups = {g.index: g.name for g in body.vertex_groups}
    for v in body.data.vertices:
        w = {}
        for e in v.groups:
            t = target(groups[e.group]); w[t] = w.get(t, 0) + e.weight
        top = sorted(w.items(), key=lambda kv: -kv[1])[:4]
        tot = sum(x for _, x in top) or 1
        acc[v.index] = [(n, x / tot) for n, x in top]
    body.vertex_groups.clear()
    vg = {}
    for i, lst in acc.items():
        for n, x in lst:
            if n not in vg: vg[n] = body.vertex_groups.new(name=n)
            vg[n].add([i], x, 'REPLACE')
    body.parent = nms
    m = body.modifiers.new('Armature', 'ARMATURE'); m.object = nms
    bpy.data.objects.remove(arm, do_unlink=True)
    print(f'FIT groups {len(vg)} verts {len(body.data.vertices)}')
    zs = [(body.matrix_world @ v.co).z for v in body.data.vertices]
    print(f'FIT height {max(zs) - min(zs):.3f} zmin {min(zs):.3f}')
    bpy.ops.wm.save_as_mainfile(filepath=OUT)


main()
