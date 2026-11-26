"""Set the body shape pose of the player character to Jodi's proportions (MXML -> MXML).

  pose_anim.py <nms/skeleton.json> <skel_jodi.json> <playercharacter_pose.anim.MXML> <out.MXML>

Environment: MBINCOMPILER (optional; with it the result is checked by a round trip).

- For every bone of skel_jodi.json with a length of its own: the local offset in **all** frames and in the StillFrame
  = Jodi's value (so it does not matter which pose the game evaluates).
- BODYSHAPE frames 360-400: rotation, offset and scale of all bones = frame 360 (rest), so that the body shape slider
  of the game's appearance editor no longer deforms Jodi.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import numpy as np

SKEL, SKEL_J, SRC, OUT = sys.argv[1:5]
orig = {j['name']: np.array(j['bind']) for j in json.load(open(SKEL))}
parent = {j['name']: j['parent'] for j in json.load(open(SKEL))}
jodi = {j['name']: np.array(j['bind']) for j in json.load(open(SKEL_J))}
local = {}
for n, m in jodi.items():
    p = parent[n]
    if p not in jodi:
        continue
    t_new = (np.linalg.inv(jodi[p]) @ m)[:3, 3]
    t_old = (np.linalg.inv(orig[p]) @ orig[n])[:3, 3]
    if np.linalg.norm(t_new - t_old) > 1e-5:
        local[n] = t_new

tree = ET.parse(SRC)
r = tree.getroot()
one = lambda e, n: [c for c in e if c.get('name') == n][0]
props = lambda e, n: [c for c in e if c.get('name') == n]
nodes = {one(n, 'Node').get('value'): tuple(int(one(n, k).get('value')) for k in ('RotIndex', 'TransIndex', 'ScaleIndex'))
         for n in props(one(r, 'NodeData'), 'NodeData')}
frames = props(one(r, 'AnimFrameData'), 'AnimFrameData')
still = one(r, 'StillFrameData')


def slot(frame, kind, i):
    a = list(one(frame, kind))
    return a[i] if i < len(a) else list(one(still, kind))[i - len(a)]


def setvec(e, keys, vals):
    for k, v in zip(keys, vals):
        one(e, k).set('value', f'{v:.6f}')


changed = 0
for n, t in local.items():
    if n not in nodes:
        print('POSE no track for', n); continue
    ti = nodes[n][1]
    for f in frames:
        setvec(slot(f, 'Translations', ti), 'XYZ', t)
    setvec(slot(frames[0], 'Translations', ti), 'XYZ', t)   # (the StillFrame, if the track lives there)
    changed += 1
ref = frames[360]
for f in frames[361:401]:
    for kind, keys in (('Rotations', 'XYZW'), ('Translations', 'XYZ'), ('Scales', 'XYZ')):
        a, b = list(one(f, kind)), list(one(ref, kind))
        for x, y in zip(a, b):
            for k in keys:   # copy the text unchanged: MBINCompiler decomposes rounded quaternions (e.g. +-0.5) wrongly
                one(x, k).set('value', one(y, k).get('value'))
tree.write(OUT, encoding='utf-8', xml_declaration=True)
print(f'POSE offsets changed: {changed} bones; frames 361-400 = frame 360')

# MBINCompiler encodes some copied rotations wrongly (depending on the frame, not on the value). Convert, read back,
# set rotations that came out wrong to the game's original value (which survives the round trip), repeat.
MBC = os.environ.get('MBINCOMPILER')
if MBC:
    src_frames = props(one(ET.parse(SRC).getroot(), 'AnimFrameData'), 'AnimFrameData')
    tmp = tempfile.mkdtemp()
    for _ in range(5):
        shutil.copy(OUT, os.path.join(tmp, 'p.MXML'))
        subprocess.run([MBC, 'convert', '-y', '-q', '-f', '-d', tmp, os.path.join(tmp, 'p.MXML')], check=True)
        os.replace(os.path.join(tmp, 'p.MBIN'), os.path.join(tmp, 'b.anim.mbin'))
        subprocess.run([MBC, 'convert', '-y', '-q', '-f', '-d', tmp, os.path.join(tmp, 'b.anim.mbin')], check=True)
        back = props(one(ET.parse(os.path.join(tmp, 'b.anim.MXML')).getroot(), 'AnimFrameData'), 'AnimFrameData')
        bad = []
        for i in range(len(frames)):
            for k, (x, y) in enumerate(zip(one(frames[i], 'Rotations'), one(back[i], 'Rotations'))):
                a = np.array([float(one(x, c).get('value')) for c in 'XYZW'])
                b = np.array([float(one(y, c).get('value')) for c in 'XYZW'])
                if abs(abs(a @ b) - 1) > 1e-4:
                    bad.append((i, k))
        if not bad:
            break
        for i, k in bad:
            x = list(one(frames[i], 'Rotations'))[k]; y = list(one(src_frames[i], 'Rotations'))[k]
            for c in 'XYZW':
                one(x, c).set('value', one(y, c).get('value'))
        print('POSE rotations set back to the original (encoding error of MBINCompiler):', bad)
        tree.write(OUT, encoding='utf-8', xml_declaration=True)
    else:
        sys.exit('POSE the round trip stays wrong')
    shutil.rmtree(tmp)
    print('POSE round trip checked')
