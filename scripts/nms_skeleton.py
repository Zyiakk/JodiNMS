"""Write the bind skeleton of the NMS player character to <out>/skeleton.json.

  nms_skeleton.py <out>

Sources: <out>/scene.json (scene_tree.py: tree, JOINTINDEX) and <out>/mxml/playercharacter.geometry.MXML
(JointBindings.InvBindMatrix). Output per core bone player01_*: name, parent, index, bind (4x4 world matrix, rows, NMS
axes: Y up, face towards -Z, the "l_" bones at +X).
"""
import json, sys, xml.etree.ElementTree as ET
import numpy as np

out = sys.argv[1]
scene = json.load(open(f'{out}/scene.json'))
root = ET.parse(f'{out}/mxml/playercharacter.geometry.MXML').getroot()
jb = next(c for c in root if c.get('name') == 'JointBindings')
inv = []
for b in jb:
    m = next(c for c in b if c.get('name') == 'InvBindMatrix')
    inv.append(np.array([float(v.get('value')) for v in m]).reshape(4, 4))

joints, stack = [], []
for x in scene:
    del stack[x['depth']:]
    if x['type'] == 'JOINT':
        par = next((s for s in reversed(stack) if s), None)
        joints.append(dict(name=x['name'], parent=par, index=int(x['attrs']['JOINTINDEX'])))
    stack.append(x['name'] if x['type'] == 'JOINT' else None)

res = []
for j in joints:
    if not j['name'].startswith('player01_'):
        continue
    m = inv[j['index']]
    # the MXML lists the matrix column by column (translation in 12..14); bind = inverse
    bind = np.linalg.inv(m.T)
    res.append(dict(j, bind=bind.round(6).tolist()))
json.dump(res, open(f'{out}/skeleton.json', 'w'), indent=1)
for j in res:
    if j['name'] in ('player01_ROOTSHJnt', 'player01_head_TopSHJnt', 'player01_l_leg_ToeSHJnt', 'player01_l_arm_WristSHJnt'):
        print(f"{j['name']:28s} idx {j['index']:3d} pos {np.round(np.array(j['bind'])[:3, 3], 3)}")
print(len(res), 'core bones')
