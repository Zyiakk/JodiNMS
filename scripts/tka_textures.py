"""Materials and textures of a look exported by tka_look.py: per (part, slot) base colour (texture x colour), normal
map, roughness / metallic, opacity; the skin with the make-up baked in.

  PYTHONPATH=<this package's folder> python scripts/tka_textures.py <look folder>

Reads look.json, writes <look folder>/tex/*.png and materials.json ({"<part>#<slot>": {...}}, the material names
tka_look_blend.py uses). Every record carries `kind` (body / cloth / hair) and `skin` (the body's skin slot); the
later steps sort the materials by these, not by names; `hidden` marks materials that draw nothing.

What it reproduces of the game, from the game's materials as tkaread reads them:
- Material parameters: the parent chain flattened (`fitting.material.collect`), fields as `describe` names them
  (base_tex, colour, ...).
- Body, slot `body_slot`: MainTex / NormalTex of the look's skin from the SkinTable (`makeup.overrides`); eyes and
  eyelashes likewise.
- Make-up: the game draws it into a render target (2048 px, cleared to (0,0,0,1)): colour = texture.rgb, opacity =
  texture.a, blend colour SrcAlpha / 1-SrcAlpha, alpha 0 / 1-SrcAlpha; skin = MainTex * target.a + target.rgb.
  AltUI paints its coloured rows (the look's "MakeupColors") over the game's pass with their colour, RGB only.
- Clothes colours: the look's "Colors" (per piece, on its colour slots), "SlotColors" (<row>#<slot>) over them;
  MainColor works as in the game's Clothes_Comp (`material.color_with`).
- BodyMask: MaskTex and MaskThreshold (from `bodystate`) are written along; the triangles are removed in
  tka_look_blend.py.
Shaders this script does not know keep what `describe` finds (often only a base texture); a material without any
texture or colour parameter is reported with a NOTE - check those in the preview render.
"""
import json
import os
import re
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tka_common import mount  # noqa: E402
from tkaread.fitting import gamevalues, makeup, material  # noqa: E402
from tkaread.formats import texdecode, texture2d  # noqa: E402

D = sys.argv[1]
TEX = os.path.join(D, 'tex')
MAX = 2048
HELPER_MATERIALS = ('clothsim', 'clothsimulation', 'transparent')     # names of materials that draw nothing


def safe(p):
    return re.sub(r'[^A-Za-z0-9._-]+', '_', p.strip('/'))[-120:]


class Textures:
    def __init__(self, src):
        self.src, self.done, self.meta = src, {}, {}

    def image(self, asset):
        """PIL image (RGBA) of a texture, at most MAX px; None when it cannot be read."""
        if asset in self.done:
            return self.done[asset]
        im = None
        got = self.src.package(asset)
        if got:
            try:
                # An 8192 px texture keeps its largest level in a .uptnl, which mods often leave out (the game then
                # shows the next level). That level is above MAX anyway: read it as empty and take one with data.
                tex = texture2d.parse(got[0], got[1], got[2], b'')
                k = next((i for i, m in enumerate(tex.mips) if max(m.w, m.h) <= MAX and m.data),
                         next((i for i, m in enumerate(tex.mips) if m.data), 0))
                m = tex.mips[k]
                im = texdecode.faces(tex.fmt, m.w, m.h, m.data, tex.faces)
                ax = str(tex.props.get('AddressX', 'TA_Wrap')); ay = str(tex.props.get('AddressY', 'TA_Wrap'))
                self.meta[asset] = {'srgb': bool(tex.props.get('SRGB', True)), 'address': (ax, ay),
                                    'normal': tex.fmt == 'PF_BC5' or 'Normalmap' in str(tex.props.get('CompressionSettings'))}
                if im is not None:
                    im = im.convert('RGBA')
                    if tex.fmt == 'PF_BC5':          # normal map with two channels: rebuild Z
                        a = np.asarray(im).astype(np.float64) / 255.0
                        x, y = a[..., 0] * 2 - 1, a[..., 1] * 2 - 1
                        z = np.sqrt(np.clip(1 - x * x - y * y, 0, 1))
                        a[..., 2] = z * 0.5 + 0.5; a[..., 3] = 1
                        im = Image.fromarray((a * 255).round().astype(np.uint8), 'RGBA')
            except Exception as e:                   # one broken texture does not stop the rest
                print('TEX unreadable', asset, type(e).__name__, e)
        self.done[asset] = im
        return im

    def save(self, asset, im=None):
        im = im if im is not None else self.image(asset)
        if im is None:
            return None
        f = safe(asset) + '.png'
        im.save(os.path.join(TEX, f))
        return f


BASE_NAME = re.compile(r'(base.?colou?r|albedo|diffuse|colou?r|_d|_bc|_col)$', re.I)


def referenced_textures(tx, params, paths):
    """(base colour, normal) of a plain material that has no parameters: picked from the textures its graph
    references. Normal maps are known by their format; the base colour is the texture named like one, or the only
    other texture. The sRGB flag does not help: mods set it wrongly."""
    normal, rest = None, []
    for ref in params.get('referenced') or []:
        a = paths.get(ref) if isinstance(ref, str) else None
        if not a or tx.image(a) is None:
            continue
        if tx.meta[a]['normal']:
            normal = normal or a
        else:
            rest.append(a)
    named = [a for a in rest if BASE_NAME.search(os.path.basename(a))]
    return (named[0] if named else rest[0] if len(rest) == 1 else None), normal


def _wrap(t, mode):
    if 'Mirror' in mode:
        return np.where(t % 2 < 1, t % 1, 1 - t % 1)
    if 'Clamp' in mode:
        return np.clip(t, 0, 1)
    return t % 1


def draw_tile(T, tx, d, color=None):
    """One tile into the target (H, W, 4, linear, 8 bit after every draw).
    color None: the game (its skin part material): colour = texture.rgb (sRGB decoded), opacity = texture.a, blend
    colour SrcAlpha / 1-SrcAlpha, alpha 0 / 1-SrcAlpha.
    color given: AltUI's K2_DrawTexture with RenderColor (linear), BLEND_Translucent in RGB only, alpha stays."""
    im = tx.image(d['texture'])
    if im is None:
        return
    size = T.shape[0]
    meta = tx.meta.get(d['texture'], {'srgb': True, 'address': ('TA_Wrap', 'TA_Wrap')})
    a = np.asarray(im).astype(np.float64) / 255.0
    x0, y0 = d['pos']; w, h = d['size']; u, v, du, dv = d['uv']
    xs = np.arange(max(0, int(np.ceil(x0 - 0.5))), min(size, int(np.ceil(x0 + w - 0.5))))
    ys = np.arange(max(0, int(np.ceil(y0 - 0.5))), min(size, int(np.ceil(y0 + h - 0.5))))
    if not len(xs) or not len(ys):
        return
    uu = _wrap(u + (xs + 0.5 - x0) / w * du, meta['address'][0])
    vv = _wrap(v + (ys + 0.5 - y0) / h * dv, meta['address'][1])
    H, W = a.shape[:2]
    # bilinear
    fx = uu * W - 0.5; fy = vv * H - 0.5
    x_0 = np.floor(fx).astype(int); y_0 = np.floor(fy).astype(int); tx_ = (fx - x_0)[None, :, None]; ty_ = (fy - y_0)[:, None, None]
    cx = lambda q: np.clip(q, 0, W - 1); cy = lambda q: np.clip(q, 0, H - 1)
    sm = lambda yy, xx: a[cy(yy)][:, cx(xx)]
    smp = (sm(y_0, x_0) * (1 - tx_) + sm(y_0, x_0 + 1) * tx_) * (1 - ty_) + (sm(y_0 + 1, x_0) * (1 - tx_) + sm(y_0 + 1, x_0 + 1) * tx_) * ty_
    rgb = srgb_to_lin(smp[..., :3]) if meta['srgb'] else smp[..., :3]
    al = smp[..., 3:4]
    if color is not None:
        rgb = rgb * np.array(color[:3]); al = al * float(color[3] if len(color) > 3 else 1.0)
    dst = T[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1].copy()
    dst[..., :3] = rgb * al + dst[..., :3] * (1 - al)
    if color is None:
        dst[..., 3:] = dst[..., 3:] * (1 - al)
    T[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1] = np.round(np.clip(dst, 0, 1) * 255) / 255


def makeup_target(g, tx, app, colors, size, clear, scale):
    """The make-up render target as the game's Jodi blueprint and AltUI's Apply Makeup Colors leave it.
    AltUI means to take the coloured rows out of the game's lists but does not (Array_RemoveItem on a Break pin works
    on a copy). What one sees in the game: the game paints every row, then AltUI paints each coloured row that is worn
    over it with its colour (RGB only, in the order of the colour map)."""
    t = makeup._Tables(g)
    order, rows, eye = makeup._load(t)
    lists = {k: list(v) for k, v in (app.get('makeup') or {}).items()}
    worn = {n.lower(): k for k, v in lists.items() for n in v}
    colored = [(n, c) for n, c in colors.items() if n.lower() in worn]
    rest = lists                                    # see above: nothing is taken out
    T = np.zeros((size, size, 4)); T[...] = clear
    game = makeup.draws(order, rows, {'makeup': rest}, None, eye, scale)
    for d in game:
        if d['texture']:
            draw_tile(T, tx, d)
    n_alt = 0
    for name, c in colored:
        for d in makeup.draws(order, rows, {'makeup': {worn[name.lower()]: [name]}}, None, eye, scale):
            if d['texture']:
                draw_tile(T, tx, d, c); n_alt += 1
    print('TEX make-up: game', len(game), 'draws, AltUI colours', n_alt, 'draws for', [c[0] for c in colored])
    return T


def bake_eye(tx, params, paths, iris_asset, iris_color, size=1024):
    """Base colour of the eyeball without the view dependence (M_EyeRefractive without refraction): sclera, iris in
    the middle (Iris UV Radius, ScaleByCenter, the limbus ring LimbusUVWidthColor), the corners darkened
    (EyeCornerDarknessColor over ShadowRadius / ShadowHardness)."""
    sca = params['scalars']; vec = params['vectors']; tex = params['textures']
    gv = lambda k, d: float(sca.get(k, d)) if isinstance(sca.get(k, d), (int, float)) else d
    col = lambda k, d: [vec[k].get(c, x) for c, x in zip('rgb', d)] if isinstance(vec.get(k), dict) else d
    sc_im = tx.image(paths.get(tex.get('ScleraColor'))) if tex.get('ScleraColor') else None
    ir_im = tx.image(iris_asset) if iris_asset else None
    yy, xx = (np.mgrid[0:size, 0:size] + 0.5) / size
    def sample(im, u, v):
        a = np.asarray(im.convert('RGB')).astype(np.float64) / 255.0
        H, W = a.shape[:2]
        return srgb_to_lin(a[np.clip((v * H).astype(int), 0, H - 1), np.clip((u * W).astype(int), 0, W - 1)])
    sclera = sample(sc_im, xx, yy) if sc_im is not None else np.full((size, size, 3), 0.8)
    sclera = sclera * np.array(col('ScleraTint', [1, 1, 1])) * gv('ScleraBrightness', 1.0)
    sbc = gv('ScaleByCenter', 1.0); r = gv('Iris UV Radius', 0.15) * sbc
    du, dv = (xx - 0.5), (yy - 0.5); dist = np.sqrt(du * du + dv * dv)
    if ir_im is not None:
        # iris UV: the circle of radius r -> [0, 1] (the pupil scaling is not rebuilt)
        iu = 0.5 + du / (2 * r); iv = 0.5 + dv / (2 * r)
        iris = sample(ir_im, iu, iv) * np.array((iris_color or [1, 1, 1])[:3])
    else:
        iris = np.zeros_like(sclera)
    lw = gv('LimbusUVWidthColor', 0.035)
    m = np.clip((r + lw * 0.5 - dist) / max(lw, 1e-6), 0, 1)[..., None]
    base = sclera * (1 - m) + iris * m
    sr = gv('ShadowRadius', 0.65); sh = gv('ShadowHardness', 0.35)
    shadow = np.clip((dist * 2 / sr - sh) / max(1 - sh, 1e-3), 0, 1)[..., None]
    base = base * (1 - shadow) + base * np.array(col('EyeCornerDarknessColor', [0.23, 0.08, 0.03])) * shadow
    return Image.fromarray((np.clip(lin_to_srgb(np.clip(base, 0, 1)), 0, 1) * 255).round().astype(np.uint8), 'RGB')


def srgb_to_lin(x):
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def lin_to_srgb(x):
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(np.clip(x, 0, None), 1 / 2.4) - 0.055)


def main():
    look = json.load(open(os.path.join(D, 'look.json')))
    os.makedirs(TEX, exist_ok=True)
    gp, g = mount()
    src = g.full
    vals = gamevalues.read(src)
    tx = Textures(src)
    snap = look['look']
    ov = look['overrides']
    piece_colors = snap.get('Colors') or {}
    slot_colors = snap.get('SlotColors') or {}
    mk_colors = snap.get('MakeupColors') or {}
    eye_colors = snap.get('EyeColors') or {}
    body_slot = str(vals.get('body_slot'))
    out = {}
    memo = {}
    for part in look['parts']:
        short = os.path.basename(part['label'])
        for k, mpath in enumerate(part['materials'] or []):
            key = f'{short}#{k}'
            is_skin = part['kind'] == 'body' and str(k) == body_slot
            if not mpath:
                out[key] = {'kind': part['kind'], 'skin': is_skin, 'base_color': [0.6, 0.6, 0.6]}
                continue
            names = []
            chain, paths = material.material_chain(mpath, src, memo, names)
            params = material.collect(chain, names[-1] if names else None)
            desc = material.describe(params, paths, None)
            slotname = part['slots'][k] if k < len(part['slots']) else None
            texs = {'base': desc['base_tex'], 'normal': desc['normal_tex'], 'opacity': desc['opacity_tex'],
                    'rough': desc['rough_tex'], 'mask': desc.get('mask_tex')}
            vec = desc.get('vectors') or {}
            color = list(desc['base_color'])
            if part['kind'] == 'body':                                   # skin, eyes, eyelashes: the look's values
                o = ov['slots'].get(body_slot) if str(k) == body_slot else ov['slots'].get(slotname)
                if o:
                    t = o.get('textures') or {}
                    texs['base'] = t.get('MainTex') or t.get('IrisTex') or texs['base']
                    texs['normal'] = t.get('NormalTex') or texs['normal']
            if part['kind'] == 'cloth':
                c = None
                if k in (part.get('color_slots') or []):
                    c = piece_colors.get(part['label']) or part.get('default_color')
                c = slot_colors.get(f"{part['label']}#{k}", c)
                if c:
                    color = material.color_with(desc['color_params'], c)
            if part['kind'] == 'hair':
                hc = (look.get('hair') or {}).get('color')
                if hc and params.get('top') == 'M_Hair_Master':
                    color = list(hc[:3])
            top = str(params.get('top') or '')
            # materials that draw nothing: helper faces of the cloth simulation and of hair
            hidden = (os.path.basename(mpath).lower() in HELPER_MATERIALS or top in ('Clothsim', 'Transparent')
                      or 'invis' in top.lower())          # the game's Shader_Invisible, mods' M_Invisible
            rough, metal = desc['roughness'], desc['metallic']
            sca, vecs, ptex = params['scalars'], params['vectors'], params['textures']
            num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
            # ShaderClothes with UseMetallicTex: an ORM texture (G roughness, B metallic)
            if top == 'ShaderClothes' and (params.get('switches') or {}).get('UseMetallicTex') and ptex.get('MetallicTex'):
                texs['orm'] = paths.get(ptex['MetallicTex'])
            # parameters with Chinese names (a mod's "Metal" material): base colour, roughness
            if isinstance(vecs.get('基础颜色'), dict):
                color = [vecs['基础颜色'].get(c, 1.0) for c in 'rgb']
            if num(sca.get('粗糙度')) is not None:
                rough = sca['粗糙度']
            if num(sca.get('Metallic')) is not None and top != 'ShaderClothes':
                metal = sca['Metallic']
            if num(sca.get('Roughness')) is not None and top not in ('ShaderClothes', 'M_Hair_Master'):
                rough = sca['Roughness']
            # materials without parameters (the colour is fixed in the shader): by the name
            if not ptex and not [v for v in vecs.values() if isinstance(v, dict) and any(v.get(c) for c in 'rgb')]:
                if 'black' in top.lower():
                    color, rough = [0.02, 0.02, 0.02], 0.45
                if 'metal' in top.lower():
                    color, metal, rough = [0.75, 0.75, 0.75], 1.0, 0.3
                if 'black' not in top.lower() and 'metal' not in top.lower() and not hidden and desc['blend'] != 'translucent':
                    gb, gn = referenced_textures(tx, params, paths)
                    if gb or gn:
                        texs['base'], texs['normal'] = texs['base'] or gb, texs['normal'] or gn
                        color = [1.0, 1.0, 1.0] if gb else color
                        print(f'TEX NOTE {key}: material {top!r} has no parameters; taken from the textures it '
                              f'references: base {os.path.basename(gb or "-")}, normal {os.path.basename(gn or "-")}')
                    else:
                        print(f'TEX NOTE {key}: material {top!r} has no texture or colour parameter (the shader holds '
                              f'its look); it gets the default colour {[round(x, 2) for x in color]}')
            if top == 'Latex':
                rough = 0.15
            if top == 'M_Hair_Master' and ptex.get('Alpha'):
                texs['opacity'] = paths.get(ptex['Alpha'])
            mask_thr = desc.get('mask_threshold')
            if part['kind'] == 'body' and top == 'ShaderSkin':
                mask_thr = look['body_state']['threshold']              # MaskThreshold from the clothes worn
            if part['kind'] == 'body' and top == 'ShaderEyelashes':
                eo = (ov['slots'].get(slotname) or {})
                lashes = next((v for kk, v in eye_colors.items() if kk.lower().startswith('lashes#')
                               and kk.split('#', 1)[1].lower() == os.path.basename(texs['base'] or '').lower()), None)
                color = list((lashes or (eo.get('vectors') or {}).get('MainColor') or color)[:3])
            rec = {'kind': part['kind'], 'skin': is_skin, 'hidden': hidden, 'material': mpath, 'top': top, 'base_color': color,
                   'roughness': rough, 'metallic': metal, 'blend': desc['blend'], 'clip': desc['clip'],
                   'two_sided': desc['two_sided'], 'mask_threshold': mask_thr}
            if part['kind'] == 'body' and top == 'M_EyeRefractive':
                eo = ov['slots'].get(slotname) or {}
                iris = (eo.get('textures') or {}).get('IrisTex') or paths.get(ptex.get('IrisTex'))
                ic = next((v for kk, v in eye_colors.items() if kk.lower() == ('iris#' + os.path.basename(iris or '')).lower()), None)
                ic = ic or (eo.get('vectors') or {}).get('IrisColor')
                rec['base_tex'] = tx.save(mpath + '_eye', bake_eye(tx, params, paths, iris, ic))
                rec['base_color'] = [1.0, 1.0, 1.0]; rec['roughness'] = 0.1
                texs = {'normal': None}
                print('TEX eye baked, iris', iris, 'colour', ic)
            for n, a in texs.items():
                if a:
                    rec[n + '_tex'] = tx.save(a)
                    rec[n + '_asset'] = a
            out[key] = rec
            print(f"TEX material {key:45s} {str(params.get('top')):22s} base {os.path.basename(texs.get('base') or rec.get('base_tex') or '-'):30s} "
                  f"colour {[round(x, 2) for x in color]} {desc['blend']}")

    # bake the make-up into the skin
    body = next(p for p in look['parts'] if p['kind'] == 'body')
    key = f"{os.path.basename(body['label'])}#{body_slot}"
    skin = out.get(key, {}).get('base_asset')
    if skin and ov.get('makeup'):
        ms = vals.get('makeup_size') or 2048
        size = int(ms[0] if isinstance(ms, (list, tuple)) else ms)
        app = makeup.complete({'hairstyle': snap['Hair'], 'hair_color': snap['HairColor'], 'skin': snap['Skin'],
                               'waist': snap['Waist'], 'boobs': snap['Boobs'], 'hip': snap['Hip'],
                               'makeup': {k: v['List'] for k, v in snap['Makeup'].items()}}, vals)
        T = makeup_target(g, tx, app, mk_colors, size, vals.get('makeup_clear') or [0, 0, 0, 1],
                          gamevalues.get(vals, 'makeup_scale'))
        Image.fromarray((T * 255).round().astype(np.uint8), 'RGBA').save(os.path.join(TEX, 'makeup_target.png'))
        base = tx.image(skin)
        if base is None:
            sys.exit(f'TEX the skin texture {skin} cannot be read (see the "TEX unreadable" line above): '
                     f'the make-up cannot be baked into it')
        base = base.resize((size, size), Image.LANCZOS)
        b = np.asarray(base).astype(np.float64) / 255.0
        lin = srgb_to_lin(b[..., :3]) * T[..., 3:] + T[..., :3]      # the target is linear (a render target without sRGB)
        res = np.dstack([lin_to_srgb(lin), np.ones(lin.shape[:2])])
        im = Image.fromarray((np.clip(res, 0, 1) * 255).round().astype(np.uint8), 'RGBA')
        out[key]['base_tex'] = tx.save(skin + '_makeup', im)
        print('TEX skin with make-up ->', out[key]['base_tex'])
    json.dump(out, open(os.path.join(D, 'materials.json'), 'w'), indent=1)
    print('TEX materials', len(out), 'textures', len(os.listdir(TEX)))


main()
