"""Render views of a fit .blend (fit_jodi.py): front, side, back, the NMS bones as red dots.

  blender -b --factory-startup <fit.blend> --python scripts/preview_fit.py -- <out prefix> [materials.json]

A check without the game: the dots must sit in Jodi's joints. With materials.json (tka_textures.py) the faces the
mod does not draw are left out. The picture is untextured: hair cards show as sheets.
"""
import math
import sys

import bpy
from mathutils import Vector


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
out = args[0]
sc = bpy.context.scene
sc.render.engine = 'BLENDER_WORKBENCH'
sc.display.shading.light = 'STUDIO'
sc.display.shading.color_type = 'OBJECT'
sc.render.resolution_x, sc.render.resolution_y = 700, 1000
sc.render.film_transparent = False
world = bpy.data.worlds.new('w'); sc.world = world; world.color = (0.18, 0.18, 0.2)
body = bpy.data.objects['Jodi']; body.color = (0.85, 0.75, 0.68, 1)
if len(args) > 1:
    drop_undrawn(body, args[1])
nms = bpy.data.objects['nms']
mat_dot = (1, 0.1, 0.1, 1)
for b in nms.data.bones:
    if 'Aux' in b.name or 'Trajectory' in b.name: continue
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.012, location=nms.matrix_world @ b.head_local)
    o = bpy.context.active_object; o.color = mat_dot; o.show_in_front = True
cam_data = bpy.data.cameras.new('cam'); cam_data.type = 'ORTHO'; cam_data.ortho_scale = 2.3
cam = bpy.data.objects.new('cam', cam_data); sc.collection.objects.link(cam); sc.camera = cam
for name, ang in (('front', 0), ('side', 90), ('back', 180)):
    a = math.radians(ang)
    cam.location = Vector((math.sin(a) * 5, -math.cos(a) * 5, 1.05))
    cam.rotation_euler = (math.radians(90), 0, a)
    sc.render.filepath = f'{out}_{name}.png'
    bpy.ops.render.render(write_still=True)
