"""World matrices of the core bones for frames of an NMS animation (MXML from MBINCompiler) -> JSON.

  anim_frames.py <nms/skeleton.json> <anim.MXML> <out.json> <frame,frame,...> [skel_jodi.json]

With skel_jodi.json (fit_jodi.py) its bones take their local offset from there (as the converted animations do in the
game), rotations still come from the animation; "bind" is then Jodi's skeleton.

Bones without a track in the animation keep their local bind pose.
Output: {frame: {bone: 4x4 (NMS axes)}, "bind": {bone: 4x4}}; input of pose_preview.py.
"""
import json, sys, xml.etree.ElementTree as ET
import numpy as np

skel = {j['name']: j for j in json.load(open(sys.argv[1]))}
r = ET.parse(sys.argv[2]).getroot()
def props(e, n): return [c for c in e if c.get('name') == n]
def one(e, n): return props(e, n)[0]
def vec(e, k): return [float(one(e, c).get('value')) for c in k]
def frame(f):
    return dict(R=[vec(q, 'XYZW') for q in one(f, 'Rotations')], T=[vec(q, 'XYZ') for q in one(f, 'Translations')],
                S=[vec(q, 'XYZ') for q in one(f, 'Scales')])
nodes = {one(n, 'Node').get('value'): (int(one(n, 'RotIndex').get('value')), int(one(n, 'TransIndex').get('value')),
         int(one(n, 'ScaleIndex').get('value'))) for n in props(one(r, 'NodeData'), 'NodeData')}
frames = [frame(f) for f in props(one(r, 'AnimFrameData'), 'AnimFrameData')]
still = frame(one(r, 'StillFrameData'))
def pick(fr, k, i): a = fr[k]; return a[i] if i < len(a) else still[k][i - len(a)]
def q2m(q):
    x, y, z, w = q
    return np.array([[1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)], [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
                     [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]])
bind = {n: np.array(j['bind']) for n, j in skel.items()}
over = {}
if len(sys.argv) > 5:
    jb = {j['name']: np.array(j['bind']) for j in json.load(open(sys.argv[5]))}
    for n, m in jb.items():
        p = skel[n]['parent']
        if p in jb: over[n] = (np.linalg.inv(jb[p]) @ m)[:3, 3]
    bind = jb
out = {}
for fi in [int(a) for a in sys.argv[4].split(',')]:
    fr = frames[min(fi, len(frames) - 1)]; W = {}
    def w(n):
        if n in W: return W[n]
        p = skel[n]['parent']; P = w(p) if p in skel else np.eye(4)
        if n in nodes:
            ri, ti, si = nodes[n]; L = np.eye(4)
            L[:3, :3] = q2m(pick(fr, 'R', ri)) @ np.diag(pick(fr, 'S', si)); L[:3, 3] = over[n] if n in over else pick(fr, 'T', ti)
        else:
            L = np.linalg.inv(bind[p] if p in skel else np.eye(4)) @ bind[n]
        W[n] = P @ L; return W[n]
    out[fi] = {n: w(n).tolist() for n in skel}
out['bind'] = {n: m.tolist() for n, m in bind.items()}
json.dump(out, open(sys.argv[3], 'w'))
print('frames', len(frames), 'written', list(out))
