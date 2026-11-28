"""NMS materials and textures of our own for the look: one atlas per material group, the UVs moved onto it.

  python -I scripts/build_textures.py <jodi_mesh.npz> <look folder> <out.npz> <mod folder>

Environment: MBINCOMPILER, MATERIAL_TEMPLATE (an uber shader material of the game as MXML, e.g. buiinnertorso),
HAIR_GAIN (optional, see below).
Inputs: the archive of export_mesh.py (triangles with material names "<part>#<slot>"), materials.json + tex/ of
tka_textures.py. Outputs:
- <out.npz>: the archive with the new UVs, without the dropped triangles, plus `group` per triangle, `groups`
  (group names) and `group_material` (game path of each group's material).
- in the mod folder: TEXTURES/JODI/<GROUP>.BASE.DDS (BC7, sRGB), .BASE.MASKS.DDS (BC5: R roughness, G metallic -
  the channel use was read off a game texture and looks right in the game), .BASE.NORMAL.DDS (BC5, X/Y),
  MODELS/.../JODI/<GROUP>.MATERIAL.MBIN.

Groups (their names are file and mesh names in the mod, so they stay as they are):
  "haut" (skin)   the body: skin, mouth, eyes
  "kleid" (dress) every piece of clothing; MaterialClass DoubleSided + _F36_DOUBLESIDED, as TKA draws clothes two-sided
  "haar" (hair)   hair and eyelashes; MaterialClass Cutout, the back faces as triangles of their own
Dropped: translucent helper faces (eye shadow overlay, mouth overlay) and materials that show nothing.
Atlas: shelf packing, width = widest tile, height rounded up to a power of two; tiles at most CAP px, single-colour
materials as a 32 px tile; the UVs of each section are moved by whole tiles (hair has v in [-1, 0]) and set into the
tile with a margin.
"""
import json
import os
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET

import etcpak
import numpy as np
from PIL import Image

NPZ, LOOK, OUT, MOD = sys.argv[1:5]
MBC = os.environ['MBINCOMPILER']
TEMPLATE = os.environ['MATERIAL_TEMPLATE']
CAP = {'haut': 2048, 'kleid': 1024, 'haar': 2048}
SOLID = 32
MARGIN = 4
CUTOUT_BITS = 4 | 16            # gDynamicFlags.y of a Cutout material, see material()
MAT_DIR = 'MODELS/COMMON/PLAYER/PLAYERCHARACTER/JODI'
TEX_DIR = 'TEXTURES/JODI'


def group_of(name, rec):
    """The material group of a material record of materials.json, None for what is not drawn."""
    if rec.get('hidden') or rec.get('blend') == 'translucent' or rec.get('top') in ('Clothsim', 'Transparent'):
        return None
    if rec.get('kind') == 'body':
        return 'haar' if rec.get('top') == 'ShaderEyelashes' else 'haut'
    if rec.get('kind') == 'hair':
        return 'haar'
    return 'kleid'


def srgb_to_lin(x):
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def lin_to_srgb(x):
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(np.clip(x, 0, None), 1 / 2.4) - 0.055)


# Hair (M_Hair_Master): TKA shows it much brighter than texture x colour. The material uses UE's hair shading with
# Scatter 10 (clamped to 1 in the G-buffer); its scattering term is sqrt(BaseColor) * (BaseColor / Luma)^(1 - shadow)
# (UE 4.27 ShadingModels.ush, HairShading, "Hack approximation for multiple scattering"), and the TT lobe goes with
# about BaseColor^0.5 as well. The uber shader's diffuse colour therefore gets BaseColor / sqrt(Luma) (the middle
# between light and shadow), times HAIR_GAIN. HAIR_GAIN 1.4 was calibrated on a screenshot of the look in TKA (hair
# next to a white jacket): a brown base texture x hair colour (0.87 0.79 0.61) -> golden blond as there.
# Brighter / darker hair: change only this number (environment HAIR_GAIN, config [tune] hair_gain).
HAIR_GAIN = float(os.environ.get('HAIR_GAIN') or 1.4)


def hair_albedo(lin):
    """Linear base colour of a hair material -> linear diffuse colour that looks as bright in the uber shader as in TKA."""
    luma = lin @ np.array([0.3, 0.59, 0.11])                      # the engine's Luminance()
    return np.clip(HAIR_GAIN * lin / np.sqrt(np.maximum(luma, 1e-4))[..., None], 0, 1)


def tiles_for(name, rec, cap):
    """(diffuse RGBA sRGB, masks RG, normal RGB) as float arrays of one size for a material."""
    tex = os.path.join(LOOK, 'tex')
    load = lambda f: np.asarray(Image.open(os.path.join(tex, f)).convert('RGBA')).astype(np.float64) / 255.0
    col = np.array(rec.get('base_color') or [1, 1, 1])[:3]
    if rec.get('base_tex'):
        base = load(rec['base_tex'])
        h, w = base.shape[:2]; s = min(1.0, cap / max(h, w))
        size = (max(4, int(w * s)), max(4, int(h * s)))
    else:
        base = None; size = (SOLID, SOLID)
    rs = lambda a: np.asarray(Image.fromarray((np.clip(a, 0, 1) * 255).round().astype(np.uint8)).resize(size, Image.LANCZOS)).astype(np.float64) / 255.0
    look = hair_albedo if rec.get('top') == 'M_Hair_Master' else (lambda lin: lin)
    if base is not None:
        b = rs(base)
        rgb = lin_to_srgb(look(srgb_to_lin(b[..., :3]) * col))    # texture x colour (linear)
        alpha = b[..., 3]
    else:
        rgb = np.broadcast_to(lin_to_srgb(look(col)), (size[1], size[0], 3)).copy(); alpha = np.ones((size[1], size[0]))
    if rec.get('opacity_tex'):
        alpha = rs(load(rec['opacity_tex']))[..., 0]
    diffuse = np.dstack([rgb, alpha])
    if rec.get('orm_tex'):
        o = rs(load(rec['orm_tex'])); masks = np.dstack([o[..., 1], o[..., 2]])
    else:
        masks = np.dstack([np.full(alpha.shape, float(rec.get('roughness', 0.8))),
                           np.full(alpha.shape, float(rec.get('metallic', 0.0)))])
    if rec.get('normal_tex'):
        normal = rs(load(rec['normal_tex']))[..., :3]
    else:
        normal = np.zeros(alpha.shape + (3,)); normal[...] = (0.5, 0.5, 1.0)
    return diffuse, masks, normal


def pack(sizes):
    """Shelf packing: [(x, y)] and (W, H); the width (a power of two from the widest tile on) chosen so that the atlas
    gets as small and as square as possible."""
    best = None
    W = 1 << (max(w for w, _ in sizes) - 1).bit_length()
    for _ in range(4):
        order = sorted(range(len(sizes)), key=lambda i: -sizes[i][1])
        pos = [None] * len(sizes); x = y = rowh = 0
        for i in order:
            w, h = sizes[i]
            if x + w > W:
                x, y, rowh = 0, y + rowh, 0
            pos[i] = (x, y); x += w; rowh = max(rowh, h)
        H = 1 << (y + rowh - 1).bit_length()
        key = (W * H, max(W, H))
        if best is None or key < best[0]:
            best = (key, pos, (W, H))
        W *= 2
    return best[1], best[2]


def mips(a, n_min=4):
    out = [a]
    while min(out[-1].shape[:2]) > n_min:
        h, w = out[-1].shape[:2]
        im = Image.fromarray((np.clip(out[-1], 0, 1) * 255).round().astype(np.uint8))
        out.append(np.asarray(im.resize((max(4, w // 2), max(4, h // 2)), Image.BOX)).astype(np.float64) / 255.0)
    return out


def dds(path, levels, fmt):
    """A DDS with all mip levels: fmt 'bc7' (DX10 header, DXGI 98 BC7_UNORM like the game's textures) or 'bc5'
    (FourCC ATI2)."""
    data = b''
    for a in levels:
        u8 = (np.clip(a, 0, 1) * 255).round().astype(np.uint8)
        h, w = u8.shape[:2]
        if fmt == 'bc7':
            data += etcpak.compress_bc7(np.ascontiguousarray(u8).tobytes(), w, h)
        else:
            rgba = np.zeros((h, w, 4), np.uint8); rgba[..., :2] = u8[..., :2]; rgba[..., 3] = 255
            data += etcpak.compress_bc5(rgba.tobytes(), w, h)
    h, w = levels[0].shape[:2]
    flags = 0x1 | 0x2 | 0x4 | 0x1000 | 0x20000 | 0x80000
    top = (w // 4) * (h // 4) * 16
    hdr = struct.pack('<4s7I44x', b'DDS ', 124, flags, h, w, top, 0, len(levels))
    if fmt == 'bc7':
        pf = struct.pack('<2I4s5I', 32, 0x4, b'DX10', 0, 0, 0, 0, 0)
        caps = struct.pack('<4I4x', 0x1000 | 0x400000 | 0x8, 0, 0, 0)
        dx10 = struct.pack('<5I', 98, 3, 0, 1, 0)                 # BC7_UNORM, Texture2D (NMS: IsSRGB in the material)
        out = hdr + pf + caps + dx10
    else:
        pf = struct.pack('<2I4s5I', 32, 0x4, b'ATI2', 0, 0, 0, 0, 0)
        caps = struct.pack('<4I4x', 0x1000 | 0x400000 | 0x8, 0, 0, 0)
        out = hdr + pf + caps
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'wb').write(out + data)


def material(group, cutout, doublesided):
    tree = ET.parse(TEMPLATE); r = tree.getroot()
    one = lambda e, n: next(c for c in e if c.get('name') == n)
    one(r, 'Name').set('value', 'Jodi_' + group)
    flags = one(r, 'Flags')
    # Only combinations the game uses itself: on the player character _F36_DOUBLESIDED occurs with MaterialClass
    # DoubleSided only (22 of 22), Cutout never with _F36. Opaque + _F36 and Cutout + _F36 are combinations the game
    # does not have (probably no shader variant for them); we do not build them.
    assert not (cutout and doublesided)
    if cutout:                  # alpha test: the MaterialClass and two bits of gDynamicFlags.y
        one(one(r, 'Class'), 'MaterialClass').set('value', 'Cutout')
        # Every Cutout material of the game has y = 21 or 53 (4130 of 4130), the opaque ones 0 or 33: the bits 4
        # and 16 come with the alpha test, 32 is on the player's materials. Without them the class alone draws the
        # faces whole (eyelashes as black patches, hair as solid strips).
        dyn = next(u for u in one(r, 'Uniforms_UInt') if one(u, 'Name').get('value') == 'gDynamicFlags')
        y = one(one(dyn, 'Values'), 'Y')
        y.set('value', str(int(y.get('value')) | CUTOUT_BITS))
    if doublesided:             # TKA's clothes are two-sided
        one(one(r, 'Class'), 'MaterialClass').set('value', 'DoubleSided')
        f = ET.SubElement(flags, 'Property', {'name': 'Flags', 'value': 'TkMaterialFlags', '_index': str(len(list(flags)))})
        ET.SubElement(f, 'Property', {'name': 'MaterialFlag', 'value': '_F36_DOUBLESIDED'})
    for s in one(r, 'Samplers'):
        n = one(s, 'Name').get('value')
        suffix = {'gDiffuseMap': 'BASE.DDS', 'gMasksMap': 'BASE.MASKS.DDS', 'gNormalMap': 'BASE.NORMAL.DDS'}.get(n)
        if suffix:
            one(s, 'Map').set('value', f'{TEX_DIR}/{group.upper()}.{suffix}')
    for u in one(r, 'Uniforms_Float'):
        if one(u, 'Name').get('value') == 'gMaterialColourVec4':
            for k in 'XYZW':
                one(one(u, 'Values'), k).set('value', '1.000000')
    tmp = os.path.join(MOD, '..', 'mat_tmp'); os.makedirs(tmp, exist_ok=True)
    src = os.path.join(tmp, f'{group}.material.MXML')
    tree.write(src, encoding='utf-8', xml_declaration=True)
    subprocess.run([MBC, 'convert', '-y', '-q', '-f', '-d', tmp, src], check=True, capture_output=True)
    dst = os.path.join(MOD, MAT_DIR.lower(), f'{group}.material.mbin')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    os.replace(os.path.join(tmp, f'{group}.material.MBIN'), dst)
    return f'{MAT_DIR}/{group.upper()}.MATERIAL.MBIN'


def main():
    d = dict(np.load(NPZ))
    recs = json.load(open(os.path.join(LOOK, 'materials.json')))
    names = [str(n) for n in d['materials']]
    UV = d['UV'].copy(); tris = d['tris']; mat = d['mat']
    groups = ['haut', 'kleid', 'haar']
    tgroup = np.full(len(tris), -1)
    per_group = {g: [] for g in groups}
    for mi, n in enumerate(names):
        g = group_of(n, recs.get(n, {}))
        if g is None or not (mat == mi).any():
            continue
        per_group[g].append(mi)
        tgroup[mat == mi] = groups.index(g)
    owner = -np.ones(len(UV), int)
    group_material = []
    for gi, g in enumerate(groups):
        mis = per_group[g]
        if not mis:                                   # a look without clothes or without hair
            group_material.append('')
            print(f'ATLAS {g:6s} no material in this look')
            continue
        # equal material values -> one tile (the sections of the hair share their texture)
        sig = lambda r: json.dumps({k: r.get(k) for k in ('base_tex', 'base_color', 'opacity_tex', 'orm_tex', 'normal_tex',
                                                          'roughness', 'metallic')}, sort_keys=True)
        uniq, tile_of = {}, []
        for mi in mis:
            tile_of.append(uniq.setdefault(sig(recs.get(names[mi], {})), len(uniq)))
        first = {t: mis[tile_of.index(t)] for t in range(len(uniq))}
        utiles = [tiles_for(names[first[t]], recs.get(names[first[t]], {}), CAP[g]) for t in range(len(uniq))]
        upos, (W, H) = pack([(t[0].shape[1], t[0].shape[0]) for t in utiles])
        tiles = [utiles[t] for t in tile_of]; pos = [upos[t] for t in tile_of]
        atlas = [np.zeros((H, W, 4)), np.zeros((H, W, 2)), np.zeros((H, W, 3))]
        atlas[1][..., 0] = 0.8; atlas[2][...] = (0.5, 0.5, 1.0)
        for mi, t, (x, y) in zip(mis, tiles, pos):
            h, w = t[0].shape[:2]
            for a, s in zip(atlas, t):
                a[y:y + h, x:x + w] = s
            vs = np.unique(tris[mat == mi])
            if (owner[vs] >= 0).any() and (owner[vs] != mi).any():
                sys.exit(f'ATLAS a vertex is used by two materials: {names[mi]}')
            owner[vs] = mi
            uv = UV[vs]
            uv = uv - np.floor(uv.min(0) + 1e-6)                 # whole tiles off (hair has v in [-1, 0])
            inset = MARGIN if w > SOLID else w / 2 - 0.5
            UV[vs, 0] = (x + inset + np.clip(uv[:, 0], 0, 1) * (w - 2 * inset)) / W
            UV[vs, 1] = (y + inset + np.clip(uv[:, 1], 0, 1) * (h - 2 * inset)) / H
        base = os.path.join(MOD, TEX_DIR.lower(), g)
        dds(base + '.base.dds', mips(atlas[0]), 'bc7')
        dds(base + '.base.masks.dds', mips(atlas[1]), 'bc5')
        dds(base + '.base.normal.dds', mips(atlas[2]), 'bc5')
        Image.fromarray((atlas[0] * 255).round().astype(np.uint8)).save(os.path.join(os.path.dirname(OUT), f'atlas_{g}.png'))
        group_material.append(material(g, cutout=(g == 'haar'), doublesided=(g == 'kleid')))
        print(f'ATLAS {g:6s} {W}x{H} materials {len(mis)}: {[names[m] for m in mis]}')
    keep = tgroup >= 0
    print('ATLAS dropped', int((~keep).sum()), 'triangles (translucent helper faces)')
    tris, mat, tgroup = tris[keep], mat[keep], tgroup[keep]
    # hair: Cutout is one-sided -> every hair triangle once more reversed, with vertices of its own (normal reversed)
    hg = groups.index('haar'); hs = tgroup == hg
    hv = np.unique(tris[hs]); newi = -np.ones(len(UV), int); newi[hv] = len(UV) + np.arange(len(hv))
    for k in ('P', 'UV', 'J', 'W'):
        src = UV if k == 'UV' else d[k]
        d[k] = np.concatenate([src, src[hv]])
    UV = d['UV']
    d['N'] = np.concatenate([d['N'], -d['N'][hv]])
    back = newi[tris[hs]][:, [0, 2, 1]]
    tris = np.concatenate([tris, back]); mat = np.concatenate([mat, mat[hs]]); tgroup = np.concatenate([tgroup, tgroup[hs]])
    print('ATLAS hair two-sided by back-face triangles:', len(back))
    d.update(UV=UV, tris=tris, mat=mat, group=tgroup, groups=np.array(groups), group_material=np.array(group_material))
    np.savez_compressed(OUT, **d)


main()
