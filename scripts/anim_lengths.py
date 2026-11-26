"""Write Jodi's bone lengths into all animations of the player character.

  python -I scripts/anim_lengths.py <animation pak> <nms/skeleton.json> <skel_jodi.json> <work folder> <out folder>

Environment: MBINCOMPILER.

The game takes the bone lengths from the animations, not from the body shape pose (seen in the game: with only the
pose changed, hips and shoulders kept the NMS widths). So for every animation below
`models/common/player/playercharacter/anims/` and for the base pose `playercharacter.anim.mbin`: for each bone with a
length of Jodi's own, the local offset is moved by (Jodi - NMS rest), in all frames or in the StillFrame (movement
that lives in the offsets is kept).
Then convert and read back: the offsets must be right and the rotations unchanged (MBINCompiler encodes some rotations
wrongly, see pose_anim.py); a file that fails is not taken over (reported).
The output keeps the game's paths; build_anims.py moves it to the player's own animation folder.
"""
import json
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from multiprocessing import Pool

import numpy as np

PAK, SKEL, SKEL_J, WORK, MOD = sys.argv[1:6]
MBC = os.environ['MBINCOMPILER']
PREFIX = 'models/common/player/playercharacter/anims/'
SKIP = ('playercharacter_pose.anim.mbin',)    # the body shape pose comes from pose_anim.py

orig = {j['name']: np.array(j['bind']) for j in json.load(open(SKEL))}
parent = {j['name']: j['parent'] for j in json.load(open(SKEL))}
jodi = {j['name']: np.array(j['bind']) for j in json.load(open(SKEL_J))}
DELTA = {}
for n, m in jodi.items():
    p = parent[n]
    if p in jodi:
        d = (np.linalg.inv(jodi[p]) @ m)[:3, 3] - (np.linalg.inv(orig[p]) @ orig[n])[:3, 3]
        if np.linalg.norm(d) > 1e-5:
            DELTA[n] = d

one = lambda e, n: [c for c in e if c.get('name') == n][0]
props = lambda e, n: [c for c in e if c.get('name') == n]


def vals(e, keys):
    return np.array([float(one(e, k).get('value')) for k in keys])


def tracks(root):
    nodes = {one(n, 'Node').get('value'): (int(one(n, 'RotIndex').get('value')), int(one(n, 'TransIndex').get('value')))
             for n in props(one(root, 'NodeData'), 'NodeData')}
    frames = props(one(root, 'AnimFrameData'), 'AnimFrameData')
    still = one(root, 'StillFrameData')
    return nodes, frames, still


def trans_elems(frames, still, ti):
    """All elements that carry the offset with index ti (one per frame, or once in the StillFrame)."""
    n_anim = len(list(one(frames[0], 'Translations'))) if frames else 0
    if ti < n_anim:
        return [list(one(f, 'Translations'))[ti] for f in frames]
    return [list(one(still, 'Translations'))[ti - n_anim]]


def all_rots(frames, still):
    out = [vals(e, 'XYZW') for f in frames for e in one(f, 'Rotations')]
    return out + [vals(e, 'XYZW') for e in one(still, 'Rotations')]


def work(rel):
    name = os.path.basename(rel)
    d = os.path.join(WORK, rel.replace('/', '_')[:-len('.anim.mbin')])
    shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
    src = os.path.join(d, 'a.anim.mbin')
    open(src, 'wb').write(PAKOBJ.read(rel))
    run = lambda f: subprocess.run([MBC, 'convert', '-y', '-q', '-f', '-d', d, f], check=True, capture_output=True)
    run(src)
    tree = ET.parse(os.path.join(d, 'a.anim.MXML')); root = tree.getroot()
    nodes, frames, still = tracks(root)
    rots0 = all_rots(frames, still)
    want = {}
    for n, dt in DELTA.items():
        if n not in nodes:
            continue
        for e in trans_elems(frames, still, nodes[n][1]):
            v = vals(e, 'XYZ') + dt
            for k, x in zip('XYZ', v):
                e.find(f"Property[@name='{k}']").set('value', repr(float(x)))
            want[id(e)] = v
    if not want:
        return rel, 'no core bones'
    tree.write(os.path.join(d, 'b.MXML'), encoding='utf-8', xml_declaration=True)
    run(os.path.join(d, 'b.MXML'))
    os.replace(os.path.join(d, 'b.MBIN'), os.path.join(d, 'c.anim.mbin'))
    run(os.path.join(d, 'c.anim.mbin'))
    back = ET.parse(os.path.join(d, 'c.anim.MXML')).getroot()
    nb, fb, sb = tracks(back)
    err_t = 0.0
    for n, dt in DELTA.items():
        if n in nodes:
            exp = [vals(e, 'XYZ') for e in trans_elems(frames, still, nodes[n][1])]
            got = [vals(e, 'XYZ') for e in trans_elems(fb, sb, nb[n][1])]
            err_t = max(err_t, max(np.abs(a - b).max() for a, b in zip(exp, got)))
    rots1 = all_rots(fb, sb)
    err_r = max((abs(abs(a @ b) - 1) for a, b in zip(rots0, rots1)), default=0)
    if len(rots0) != len(rots1) or err_t > 2e-3 or err_r > 1e-4:
        return rel, f'ERROR round trip: offset {err_t:.4f}, rotation {err_r:.5f}'
    out = os.path.join(MOD, rel)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    shutil.copy(os.path.join(d, 'c.anim.mbin'), out)
    shutil.rmtree(d)
    return rel, 'ok'


def init():
    global PAKOBJ
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import hgpak
    PAKOBJ = hgpak.Pak(PAK)


if __name__ == '__main__':
    init()
    rels = [n for n in PAKOBJ.names() if n.startswith(PREFIX) and n.endswith('.anim.mbin') and not n.endswith(SKIP)]
    # the base pose of the player character (2 frames; the game uses it e.g. while loading and teleporting)
    rels += [n for n in PAKOBJ.names() if n == 'models/common/player/playercharacter/playercharacter.anim.mbin']
    if os.environ.get('ANIM_ONLY'):   # for tests: only paths with this substring
        rels = [n for n in rels if os.environ['ANIM_ONLY'] in n]
    print(f'ANIM {len(rels)} animations, {len(DELTA)} bones with a length of Jodi\'s own')
    with Pool(os.cpu_count(), initializer=init) as pool:
        res = pool.map(work, rels, chunksize=4)
    bad = [(r, s) for r, s in res if s not in ('ok', 'no core bones')]
    for r, s in bad:
        print('ANIM', s, r)
    print(f'ANIM ok {sum(s == "ok" for _, s in res)} of {len(res)}'
          f' ({sum(s == "no core bones" for _, s in res)} without core bones are left to the game)')
