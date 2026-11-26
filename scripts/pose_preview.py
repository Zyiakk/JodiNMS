"""Render a fit .blend in poses from anim_frames.py (front and side per frame), to check the rigging without the game.

  blender -b --factory-startup <fit.blend> --python scripts/pose_preview.py -- <frames.json> <out prefix> [materials.json]

With materials.json (tka_textures.py) the faces the mod does not draw are left out. The pictures are untextured:
hair cards show as sheets.
"""
import json, math, sys
import bpy
from mathutils import Matrix, Vector


def drop_undrawn(body, materials_json):
    """Remove the faces the mod will not draw (helper faces of cloth simulation and hair, translucent materials), so
    that the picture shows what the game will show."""
    import json
    import bmesh
    mats = json.load(open(materials_json))
    rec = lambda m: (mats.get(m.name) or {}) if m else {}
    gone = {i for i, m in enumerate(body.data.materials)
            if rec(m).get('hidden') or rec(m).get('blend') == 'translucent' or rec(m).get('top') in ('Clothsim', 'Transparent')}
    bm = bmesh.new(); bm.from_mesh(body.data)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.material_index in gone], context='FACES')
    bm.to_mesh(body.data); bm.free()


args = sys.argv[sys.argv.index('--') + 1:]
frames_json, out = args[:2]
N2B = Matrix(((-1, 0, 0, 0), (0, 0, 1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))
frames = json.load(open(frames_json))
sc = bpy.context.scene
sc.render.engine = 'BLENDER_WORKBENCH'; sc.display.shading.light = 'STUDIO'; sc.display.shading.color_type = 'OBJECT'
sc.render.resolution_x, sc.render.resolution_y = 600, 900
w = bpy.data.worlds.new('w'); sc.world = w; w.color = (0.18, 0.18, 0.2)
body = bpy.data.objects['Jodi']; body.color = (0.85, 0.75, 0.68, 1)
if len(args) > 2:
    drop_undrawn(body, args[2])
nms = bpy.data.objects['nms']
for b in nms.data.bones: b.inherit_scale = 'NONE'
bindB = {b.name: b.matrix_local.copy() for b in nms.data.bones}
cam_data = bpy.data.cameras.new('cam'); cam_data.type = 'ORTHO'; cam_data.ortho_scale = 2.6
cam = bpy.data.objects.new('cam', cam_data); sc.collection.objects.link(cam); sc.camera = cam
order = sorted(nms.pose.bones, key=lambda pb: len(pb.bone.parent_recursive))
bind = {n: Matrix(m) for n, m in frames.pop('bind').items()}
for fi, W in frames.items():
    for pb in order:   # deformation = world(frame) * world(bind)^-1, in Blender axes, on the bone's rest pose
        n = pb.name
        if n not in W: continue
        pb.matrix = N2B @ Matrix(W[n]) @ bind[n].inverted() @ N2B.inverted() @ bindB[n]
        bpy.context.view_layer.update()
    for name, ang in (('front', 0), ('side', 90)):
        a = math.radians(ang)
        cam.location = Vector((math.sin(a) * 5, -math.cos(a) * 5, 1.0)); cam.rotation_euler = (math.radians(90), 0, a)
        sc.render.filepath = f'{out}_f{fi}_{name}.png'; bpy.ops.render.render(write_still=True)
