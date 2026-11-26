"""Prepare the player character for the mod: hide all its meshes, put its bones on Jodi's proportions, hang in the
reference to Jodi's sub-scene (build_part.py).

  python -I scripts/build_mod.py <mod folder>

Environment: GAME_SRC (the originals playercharacter.scene / .geometry / .geometry.data), SCENE_MXML and
DESCRIPTOR_MXML (MXML of the originals), SKEL (nms/skeleton.json), SKEL_JODI (the skeleton with Jodi's proportions
from fit_jodi.py), JODI_SCENE (game path of Jodi's sub-scene), MBINCOMPILER. Animations, pose and entity:
build_anims.py.

- Hiding: in the stream data file the first three indices of every mesh become 0 (a degenerate triangle), in the scene
  BATCHCOUNT = 3. The equipment can still be chosen in the game, nothing of it is drawn.
- Bones: JointBindings (inverse bind matrix, local rest pose) and the scene's joints of the 68 core bones on Jodi.
- The reference `JodiPart` (a REFERENCE node below `_Player_Main`; its name has no leading "_", so no descriptor
  choice switches it off) and the scene path in the `ReferencePaths` of `_PLAYER_MAIN` in
  `playercharacter.descriptor.mbin` (without that the game does not load the sub-scene).
- The geometry MBIN is patched in place (MBINCompiler reorders it when converting back), scene and descriptor go
  through MXML and MBINCompiler (the scene comes back byte-identical except for the version stamp, which we restore).
"""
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

MOD = sys.argv[1]
SRC = os.environ['GAME_SRC']
MBC = os.environ['MBINCOMPILER']
JODI_SCENE = os.environ['JODI_SCENE']
REL = 'models/common/player/playercharacter'


def mbc(path):
    """MXML <-> MBIN in the folder of the file."""
    subprocess.run([MBC, 'convert', '-y', '-q', '-f', '-d', os.path.dirname(path), path], check=True)


def child(node, name):
    return node.find(f"Property[@name='{name}']")


def patch_joint_bindings(geo, skel, skel_jodi):
    """JointBindings (list at 0xA0, 104 bytes each) of the core bones on Jodi: InvBindMatrix (column by column) and
    the local rest pose BindRotate (+64), BindScale (+80), BindTranslate (+92)."""
    rel, _ = struct.unpack_from('<QI', geo, 0xA0)
    jb_at = 0xA0 + rel
    orig = {j['index']: np.array(j['bind']) for j in skel}
    for j in skel_jodi:
        at = jb_at + 104 * j['index']
        old = np.array(struct.unpack_from('<16f', geo, at)).reshape(4, 4).T
        assert np.allclose(old, np.linalg.inv(orig[j['index']]), atol=1e-4), j['name']
        struct.pack_into('<16f', geo, at, *np.linalg.inv(np.array(j['bind'])).T.flatten())
    for i, (q, sc, t) in g.local_bind(skel, skel_jodi).items():
        struct.pack_into('<4f3f3f', geo, jb_at + 104 * i + 64, *q, *sc, *t)


def hide_meshes(data, scene_root):
    """Make every mesh of the player character invisible: per entry of the stream data file the first three indices
    0, per MESH node BATCHCOUNT 3. By the entries of the data file, not by names: `lights` and `Lights` have the same
    IdString and hash (by names, `lights` of one alien head kept a real triangle)."""
    for e in data.entries():
        if e['isz'] >= 6:
            struct.pack_into('<3H', data.buf, e['voff'] + e['vsz'], 0, 0, 0)
    n = 0
    for node in scene_root.iter('Property'):
        typ = child(node, 'Type')
        if node.get('value') != 'TkSceneNodeData' or typ is None or typ.get('value') != 'MESH':
            continue
        attrs = {child(a, 'Name').get('value'): child(a, 'Value') for a in child(node, 'Attributes')}
        attrs['BATCHCOUNT'].set('value', '3')
        attrs['BATCHSTARTGRAPH'].set('value', '0')
        n += 1
    return n


def add_reference(scene_root):
    """Hang the reference `JodiPart` -> JODI_SCENE in next to `_Head_Atlas` (whose REFERENCE node is the template)."""
    parent_of = {c: p for p in scene_root.iter('Property') for c in p}
    ref = next(n for n in scene_root.iter('Property')
               if child(n, 'Name') is not None and child(n, 'Name').get('value') == '_Head_Atlas'
               and child(n, 'Type') is not None and child(n, 'Type').get('value') == 'REFERENCE')
    new = copy.deepcopy(ref)
    child(new, 'Name').set('value', 'JodiPart')
    if child(new, 'NameHash') is not None:
        child(new, 'NameHash').set('value', str(g.name_hash('JodiPart')))
    for a in child(new, 'Attributes'):
        if child(a, 'Name').get('value') == 'SCENEGRAPH':
            child(a, 'Value').set('value', JODI_SCENE)
    kids = parent_of[ref]
    new.set('_index', str(len(list(kids))))
    kids.append(new)


def write_descriptor(out, tmp):
    """playercharacter.descriptor.mbin with JODI_SCENE in the ReferencePaths of the always active `_PLAYER_MAIN`."""
    dt = ET.parse(os.environ['DESCRIPTOR_MXML'])
    main_d = next(d for d in dt.getroot().iter('Property')
                  if d.get('value') == 'TkResourceDescriptorData' and d.get('_id') == '_PLAYER_MAIN')
    rp = child(main_d, 'ReferencePaths')
    ET.SubElement(rp, 'Property', {'name': 'ReferencePaths', 'value': JODI_SCENE.replace('\\', '/'),
                                   '_index': str(len(list(rp)))})
    path = os.path.join(tmp, 'playercharacter.descriptor.MXML')
    dt.write(path, encoding='utf-8', xml_declaration=True)
    mbc(path)
    shutil.copy(os.path.join(tmp, 'playercharacter.descriptor.MBIN'), os.path.join(out, 'playercharacter.descriptor.mbin'))


def main():
    skel = json.load(open(os.environ['SKEL']))
    skel_jodi = json.load(open(os.environ['SKEL_JODI']))
    data = g.DataFile(os.path.join(SRC, 'playercharacter.geometry.data.mbin.pc'))
    geo = bytearray(open(os.path.join(SRC, 'playercharacter.geometry.mbin.pc'), 'rb').read())
    scene_xml = ET.parse(os.environ['SCENE_MXML'])
    root = scene_xml.getroot()

    patch_joint_bindings(geo, skel, skel_jodi)
    print('MOD bind matrices replaced:', len(skel_jodi))
    print(f'MOD hidden: {hide_meshes(data, root)} meshes')
    print('MOD scene joints on Jodi:', g.set_scene_joints(root, skel, skel_jodi))
    add_reference(root)
    print('MOD reference JodiPart ->', JODI_SCENE)

    out = os.path.join(MOD, REL)
    os.makedirs(out, exist_ok=True)
    tmp = os.path.join(MOD, '..', 'mod_tmp')
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    write_descriptor(out, tmp)
    data.save(os.path.join(out, 'playercharacter.geometry.data.mbin.pc'))
    open(os.path.join(out, 'playercharacter.geometry.mbin.pc'), 'wb').write(geo)
    scene_path = os.path.join(tmp, 'playercharacter.scene.MXML')
    scene_xml.write(scene_path, encoding='utf-8', xml_declaration=True)
    mbc(scene_path)
    sb = bytearray(open(os.path.join(tmp, 'playercharacter.scene.MBIN'), 'rb').read())
    sb[:0x20] = open(os.path.join(SRC, 'playercharacter.scene.mbin'), 'rb').read()[:0x20]   # the version stamp as in the original
    open(os.path.join(out, 'playercharacter.scene.mbin'), 'wb').write(sb)
    shutil.rmtree(tmp)
    print('MOD written to', out)


main()
