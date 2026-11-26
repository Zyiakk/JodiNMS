"""Material instances -> a plain description. collect() flattens a parent chain (the child wins) over the parameter
defaults of the top Material (CachedExpressionData), describe() maps the parameter names the clothes materials use
(material_map.json) onto a few fields; whatever it cannot place sets approx. The body's materials (Jodi's skin, eyes,
eyelashes, eyelids, mouth overlay, hair, scalp) get a program: base colour and opacity as their compiled base pass pixel
shader computes them (fitting.programs), with the parameters it reads as
"inputs". What such a program needs of the material's shader map - the parameter defaults it was compiled with, which
ReferencedTextures entry a texture reads, each texture's sampler source - comes from the map in the player's game
(handed in as shaders, with its uniform set); without it the plain description stays (program "preview"), with the
finding."""
import json, os, re, struct
import tkaread.converters  # noqa: F401
from tkaread.fitting.props import dump_bytes
from tkaread.fitting import programs, sources
from tkaread.formats.pak import PakError

with open(os.path.join(os.path.dirname(__file__), "material_map.json"), encoding="utf-8") as _f:
    MAP = json.load(_f)

DEFAULT_CLIP = 0.3333
MAX_DEPTH = 8
_OBJ = re.compile(r"^(?:import|export):(.+?)(?: \([^()]*\))?$")
_OBJ_CLASS = re.compile(r"^(?:import|export):.+? \(([^()]*)\)$")
_BLEND = {"BLEND_Masked": "masked", "BLEND_Translucent": "translucent", "BLEND_Additive": "additive"}
# EMaterialParameterType 0 scalar, 1 vector, 2 texture: RuntimeEntries[i] names the parameters, *Values holds the defaults
_DEFAULT_KINDS = (("RuntimeEntries", "ScalarValues", "scalars"), ("RuntimeEntries[1]", "VectorValues", "vectors"),
                  ("RuntimeEntries[2]", "TextureValues", "textures"))
PROGRAMS = {"ShaderSkin": "skin", "M_EyeRefractive": "eye", "ShaderEyelashes": "eyelashes", "Shader_Unlit": "unlit",
            "M_Hair_Master": "hair", "ShaderPrincipled": "principled", "Female_Mouth_Overlay": "mouth_overlay"}
# PROGRAMS goes by the top Material's name: the parent's, or for a Material on the mesh itself (Female_Mouth_Overlay) its
# own. Female_Mouth (Jodi's slot 1) and Scalp_mat (the hair's scalp) are ShaderPrincipled instances with static
# permutations of their own.
# Skin_Jodi's MakeupTex and Jodi_Base's Makeup Tex: the render target Update Makeup Texture Ex draws into (fitting.makeup)
SKIN_RENDER_TARGET = "/Game/Project/Character/Jodi/Body/Skin_RenderTarget"


def _name(v):
    return (v or {}).get("Name") if isinstance(v, dict) else v


def _obj_name(text):
    m = _OBJ.match(text) if isinstance(text, str) else None
    return m.group(1) if m else None


def defaults(link):
    """The parameter defaults a Material keeps in CachedExpressionData (what an instance gets for a parameter no link sets)."""
    out = {"scalars": {}, "vectors": {}, "textures": {}}
    ced = link.get("CachedExpressionData") if isinstance(link, dict) else None
    params = ced.get("Parameters") if isinstance(ced, dict) else None
    if not isinstance(params, dict):
        return out
    for entries, values, dest in _DEFAULT_KINDS:
        entry = params.get(entries)
        infos = (entry.get("ParameterInfos") or []) if isinstance(entry, dict) else []
        vals = params.get(values) if isinstance(params.get(values), list) else []
        for info, value in zip(infos, vals):
            n = _name(info)
            if n is not None:
                out[dest][n] = value
    return out


def referenced(link):
    """CachedExpressionData.ReferencedTextures of a Material (the textures its expressions sample, by TextureIndex)."""
    ced = link.get("CachedExpressionData") if isinstance(link, dict) else None
    refs = ced.get("ReferencedTextures") if isinstance(ced, dict) else None
    return list(refs) if isinstance(refs, list) else []


def owner(chain):
    """Which link of a material chain (props dicts, child first, the top Material last) owns the shader map the engine
    renders the first link with: the nearest instance with bHasStaticPermutationResource (its own
    StaticPermutationMaterialResources), else the base Material (FMaterialInstanceResource::GetMaterialNoFallback,
    MaterialInstance.cpp:185-201; UMaterialInstance::GetUsedTexturesAndIndices :1517-1530). -> index into chain."""
    for i, link in enumerate(chain[:-1] if len(chain) > 1 else []):
        if link.get("bHasStaticPermutationResource"):
            return i
    return len(chain) - 1


def collect(chain, name=None):
    """Parameters of a chain of props dicts (child first): the top Material's defaults first, then the links from the
    parent down, so the child wins. name: the package of the chain's last link (material_chain's names); when no link
    names a parent, the chain is a Material used directly and its own name is the top."""
    out = {"textures": {}, "vectors": {}, "scalars": {}, "switches": {}, "blend": "BLEND_Opaque", "two_sided": False,
           "clip": DEFAULT_CLIP, "top": None, "referenced": []}
    if chain:                                             # the last link is the top; only a Material has these
        d = defaults(chain[-1])
        for k in ("textures", "vectors", "scalars"):
            out[k].update(d[k])
        out["referenced"] = referenced(chain[-1])
        own = chain[owner(chain)]
        if own is not chain[-1] and isinstance(own.get("CachedReferencedTextures"), list) and own["CachedReferencedTextures"]:
            # an instance with a static permutation of its own renders with its own map, whose TextureIndex points into
            # its CachedReferencedTextures (FMaterialResource::GetReferencedTextures, engine MaterialShared.cpp:1127-1140)
            out["referenced"] = list(own["CachedReferencedTextures"])
    for link in reversed(chain):
        static = link.get("StaticParameters")
        for p in (static.get("StaticSwitchParameters") or []) if isinstance(static, dict) else []:
            n = _name(p.get("ParameterInfo"))
            if n is not None:
                out["switches"][n] = bool(p.get("Value"))
        for key, dest in (("TextureParameterValues", "textures"), ("VectorParameterValues", "vectors"),
                          ("ScalarParameterValues", "scalars")):
            for p in link.get(key) or []:
                n = _name(p.get("ParameterInfo"))
                if n is not None:
                    out[dest][n] = p.get("ParameterValue")
        for src in (link, link.get("BasePropertyOverrides") or {}):
            if not isinstance(src, dict):
                continue
            if "BlendMode" in src:
                out["blend"] = src["BlendMode"]
            if "TwoSided" in src:
                out["two_sided"] = bool(src["TwoSided"])
            if "OpacityMaskClipValue" in src:
                out["clip"] = src["OpacityMaskClipValue"]
    for link in reversed(chain):                          # the link nearest the top that names a parent
        if link.get("Parent"):
            out["top"] = _obj_name(link["Parent"])
            break
    else:
        if chain and name:
            out["top"] = name.rsplit("/", 1)[-1]
    return out


def _first(names, table):
    return next((n for n in names if n in table), None)


def _rgb(v):
    if isinstance(v, dict):
        return [v.get("r", 0), v.get("g", 0), v.get("b", 0)]
    return None


def _num(v):
    if isinstance(v, dict):
        v = v.get("r")
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


WHITE_TEXTURE = [1.0, 1.0, 1.0, 1.0]   # a texture parameter that resolves to nothing: GWhiteTexture


def _makeup_source(ref, path, textures):
    """What the skin's base pass reads as MakeupTex: Skin_RenderTarget, which Jodi_Base draws the makeup into
    ("target"); another render target, never drawn into by the game: its clear colour ("constant" with its package as
    "rt", whose colour the caller reads); a texture: sampled as a program texture; nothing: the engine's white texture."""
    if path and path.lower() == SKIN_RENDER_TARGET.lower():
        return {"source": "target"}
    m = _OBJ_CLASS.match(ref) if isinstance(ref, str) else None
    if path and m and m.group(1).startswith("TextureRenderTarget"):
        return {"source": "constant", "rt": path}
    if path:
        textures["MakeupTex"] = path
        return {"source": "texture"}
    return {"source": "constant", "value": list(WHITE_TEXTURE)}


def _unavailable(shaders):
    if shaders is None:
        return {"reason": "no_store", "detail": "no shader store"}
    if hasattr(shaders, "reason"):                        # a ShaderUnavailable
        return {"reason": shaders.reason, "detail": shaders.detail}
    return {"reason": "not_found", "detail": "no shader map"}


def describe(params, texture_paths, shaders=None):
    """The plain material description of collected parameters. texture_paths: {reference text: package path}. shaders:
    the shader map of a body material from the player's game (uniforms, qualities, quality_level, differs), a
    ShaderUnavailable (reason, detail) or None: the program then stays "preview" with the finding under "shaders"
    ({"program", "reason", "detail"})."""
    tex = params.get("textures") or {}
    vec = params.get("vectors") or {}
    sca = params.get("scalars") or {}
    path_of = {n: texture_paths.get(ref) for n, ref in tex.items()}
    approx = params.get("top") not in MAP["known"]

    def named(field):
        n = _first(MAP[field], tex)
        return path_of.get(n) if n else None

    def patterned(field, skip=None):
        pat = re.compile(MAP["patterns"][field])
        for n, p in path_of.items():
            if p and p != skip and pat.search(p):
                return p
        return None
    base = named("base_tex")
    if base is None:
        base = patterned("base_tex")
        approx = True
    normal = named("normal_tex") or patterned("normal_tex", base)
    color = None
    n = _first(MAP["base_color"], vec)
    color_param, tint_used = n, None
    if n:
        color = _rgb(vec[n])
    scalar = lambda field: next((_num(src[k]) for src in (sca, vec) for k in MAP[field] if k in src and _num(src[k]) is not None), None)
    rough, metal = scalar("roughness"), scalar("metallic")
    if any(_num(sca.get(k)) not in (None, 1, 1.0) for k in MAP.get("tiling", [])):
        approx = True                                     # textures repeated over the piece: described once
    if any(_num(sca.get(k)) not in (None, 0, 0.0) for k in MAP.get("off_when_zero", [])):
        approx = True                                     # e.g. the colour texture greyed before the tint: not described
    packed = vec.get("Metallic") if params.get("top") == "ShaderClothes" else None
    if params.get("top") == "ShaderClothes" and (params.get("switches") or {}).get("UseMetallicTex") and "MetallicTex" in tex:
        packed, rough, metal = None, 0.5, 0.0             # the ORM texture drives them (not read here) and the vector is unused
        approx = True
    if isinstance(packed, dict):                          # ShaderClothes: Metallic = (AO, roughness, metallic, tint)
        rough, metal = _num({"r": packed.get("g")}), _num({"r": packed.get("b")})
        tint = _num({"r": packed.get("a")})
        if color and tint is not None:                    # Lerp(MainTex, MainTex x MainColor, tint)
            color = [1.0 + (c - 1.0) * tint for c in color]
            tint_used = tint
    n = _first(MAP["rough_tex"], tex)
    n2 = _first(MAP["opacity_tex"], tex)
    # without a colour parameter the texture shows as it is; a gray only stands in for a missing texture
    out = {"base_tex": base, "base_color": color or ([1.0, 1.0, 1.0] if base else [0.6, 0.6, 0.6]), "normal_tex": normal,
            "rough_tex": path_of.get(n) if n else None, "roughness": 0.8 if rough is None else rough,
            "metallic": 0.0 if metal is None else metal, "opacity_tex": path_of.get(n2) if n2 else None,
            "blend": _BLEND.get(params.get("blend"), "opaque"), "clip": params.get("clip", DEFAULT_CLIP),
            "two_sided": bool(params.get("two_sided")), "approx": approx,
            "vectors": {k: [v.get(c, 0.0) for c in "rgba"] for k, v in vec.items() if isinstance(v, dict)}}
    out["color_params"] = {"param": color_param, "tint": tint_used, "base_color": list(out["base_color"])}
    # ShaderSkin's pixel shader (Skin_Jodi) discards where MaskTex exceeds MaskThreshold in a channel (fitting.bodystate)
    skin = params.get("top") == "ShaderSkin"
    thr = vec.get("MaskThreshold") if skin else None
    out["mask_tex"] = path_of.get("MaskTex") if skin else None
    out["mask_threshold"] = [thr.get(k, 1.0) for k in "rgba"] if isinstance(thr, dict) else None
    program = PROGRAMS.get(params.get("top"), "preview")
    out["program"] = program
    if program != "preview" and not programs.exact(program, shaders):
        out["shaders"] = dict(_unavailable(shaders), program=program)
        out["program"], out["approx"] = "preview", True
    elif program != "preview":
        u = shaders.uniforms
        refs = params.get("referenced") or []
        refpath = lambda i: texture_paths.get(refs[i]) if 0 <= i < len(refs) and refs[i] else None
        unnamed = dict(zip(("#%d" % k for k in range(len(programs.UNNAMED.get(program, ())))),
                           programs.UNNAMED.get(program, ())))
        textures, samplers = {n: path_of.get(n) for n in programs.TEXTURES.get(program, ())}, {}
        for key, t in u.textures.items():
            n = unnamed.get(key, t.name)
            if n is None:
                continue
            samplers[n] = t.source
            if not textures.get(n) and not (program == "skin" and n == "MakeupTex"):    # the skin's: _makeup_source
                # every texture of the uniform set, as the engine fills it: the parameter's value from the chain, else
                # (a texture without a parameter, or a parameter no link sets) ReferencedTextures at its TextureIndex
                # (GetTextureParameterValue, engine MaterialUniformExpressions.cpp:75-100)
                textures[n] = (path_of.get(n) if t.name is not None else None) or refpath(t.index)
        for n in programs.UNNAMED.get(program, ()):
            textures.setdefault(n, None)
        scalars = {n: v for n, v in sca.items() if _num(v) is not None}
        switches = params.get("switches") or {}
        for n, on in programs.switches(program, switches, [t.name for t in u.textures.values()]).items():
            scalars[n] = 1.0 if on else 0.0
        out["switches_assumed"] = programs.assumed(program, switches)
        out["inputs"] = {"textures": textures,
                         "vectors": {n: [v.get(k, 0.0) for k in "rgba"] for n, v in vec.items() if isinstance(v, dict)},
                         "scalars": scalars, "samplers": samplers,
                         "defaults": {"scalars": dict(u.defaults["scalars"]),
                                      "vectors": {n: list(v) for n, v in u.defaults["vectors"].items()}},
                         "qualities": list(shaders.qualities), "map_quality": shaders.quality_level,
                         "differs": list(shaders.differs),
                         # the program's texture name of each texture of the uniform set (its key, in buffer order)
                         "by_key": {key: unnamed.get(key, t.name) for key, t in u.textures.items()}}
        if program == "skin":
            out["inputs"]["makeup"] = _makeup_source(tex.get("MakeupTex"), path_of.get("MakeupTex"), textures)
        out["approx"] = False
    return out


def color_with(color_params, c):
    """The base colour describe makes when the material's MainColor is c (Clothes_Comp.Change Color sets it on the MID):
    c's RGB, under ShaderClothes with the tint over Metallic.a; a material whose colour is another parameter keeps its
    own (color_params: describe's "color_params")."""
    cp = color_params or {}
    if str(cp.get("param") or "").lower() != "maincolor":
        return list(cp.get("base_color") or [0.6, 0.6, 0.6])
    color = [float(x) for x in list(c)[:3]]
    if cp.get("tint") is not None:
        color = [1.0 + (x - 1.0) * float(cp["tint"]) for x in color]
    return color


def _load(asset, src):
    """(package, props dict, class) of the material export in a package, or None."""
    from uasset_pkg import Package
    try:
        got = src.package(asset)
    except PakError:                                      # a corrupt pak entry ends the chain like a missing package
        return None
    if not got:
        return None
    try:
        from tkaread.fitting import profile
        with profile.step("props_read"):
            pkg = Package.from_bytes(got[0], got[1])
            ents = dump_bytes(got[0], got[1])
        for ent in ents.values():
            if ent.get("class") in ("MaterialInstanceConstant", "Material") and "props" in ent:
                return pkg, ent["props"], ent["class"], bool(ent.get("misread"))
    except (ValueError, IndexError, KeyError, NotImplementedError, struct.error, UnicodeDecodeError):
        return None                                       # a broken or foreign package ends the chain like a missing one
    return None


# FSubsurfaceProfileStruct's dual specular defaults ((engine) Engine/Classes/Engine/SubsurfaceProfile.h:108-110)
SUBSURFACE_DEFAULTS = {"Roughness0": 0.75, "Roughness1": 1.30, "LobeMix": 0.85}


def subsurface_profile_ref(chain):
    """The reference text of the SubsurfaceProfile a material renders with: an instance's own only with
    bOverrideSubsurfaceProfile, else its parent's ((engine) Engine/Private/Materials/MaterialInstance.cpp:4471-4479); the
    Material's own. None: no profile (the default one, allocation 0)."""
    for props in chain:
        if "Parent" not in props:                         # the Material
            return props.get("SubsurfaceProfile") or None
        if props.get("bOverrideSubsurfaceProfile"):
            return props.get("SubsurfaceProfile") or None
    return None


def _load_any(asset, src, cls):
    """The props of the export of class cls in a package, or None."""
    try:
        got = src.package(asset)
    except PakError:
        return None
    if not got:
        return None
    try:
        for ent in dump_bytes(got[0], got[1]).values():
            if ent.get("class") == cls and "props" in ent:
                return ent["props"]
    except (ValueError, IndexError, KeyError, NotImplementedError, struct.error, UnicodeDecodeError):
        return None
    return None


def subsurface_settings(asset, src):
    """The dual specular settings {Roughness0, Roughness1, LobeMix} of a SubsurfaceProfile package (its Settings, the
    struct's defaults where the asset sets none); None when the package is not there."""
    props = _load_any(asset, src, "SubsurfaceProfile")
    if props is None:
        return None
    st = props.get("Settings") if isinstance(props.get("Settings"), dict) else {}
    return {k: float(st.get(k, d)) for k, d in SUBSURFACE_DEFAULTS.items()}


def material_chain(asset, src, memo=None, names=None, misread=None):
    """-> (chain of props dicts, child first; {texture reference text: package path}). Follows Parent up to a Material, at
    most MAX_DEPTH links; stops quietly where a package is missing. memo: a dict kept over one prepare, so a package that
    several instances share (their parent) is read once. names: a list that gets the package of each link. misread: a list
    that gets each link whose properties the guarded reader found misread (formats.props)."""
    chain, paths, seen = [], {}, set()
    while asset and asset not in seen and len(chain) < MAX_DEPTH:
        seen.add(asset)
        if memo is None:
            got = _load(asset, src)
        else:
            if asset not in memo:
                memo[asset] = _load(asset, src)
            got = memo[asset]
        if not got:
            break
        pkg, props, cls = got[:3]
        if misread is not None and len(got) > 3 and got[3]:
            misread.append(asset)                         # a runaway count refused in its properties (formats.props)
        chain.append(props)
        if names is not None:
            names.append(asset)
        refs = [p.get("ParameterValue") for p in props.get("TextureParameterValues") or []]
        if isinstance(props.get("CachedReferencedTextures"), list):
            refs += [r for r in props["CachedReferencedTextures"] if r]
        if cls == "Material":                             # the defaults and the textures its expressions sample
            refs += list(defaults(props)["textures"].values()) + referenced(props)
        if props.get("SubsurfaceProfile"):                # the profile's package (subsurface_profile_ref)
            refs.append(props["SubsurfaceProfile"])
        for ref in refs:
            tp = sources.ref_path(pkg, ref) if ref else None
            if tp:
                paths[ref] = tp
        if cls == "Material":
            break
        asset = sources.ref_path(pkg, props.get("Parent"))
    return chain, paths
