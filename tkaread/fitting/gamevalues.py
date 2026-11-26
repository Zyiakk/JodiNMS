"""The values these readers take from the game's assets, read at run time from the player's own install
(nothing taken from the game is carried in this code). Each value comes from where the game keeps it: a class default
object or a component template (formats.props), a literal a Blueprint graph passes to a call (formats.kismet), the
scale tracks of an AnimSequence (formats.animseq), a render target asset, a UserDefinedEnum. What is read, by key of read()'s values:

* "save_defaults": Settings_Save's class defaults of FSR, DLSS, Sharpen and MirrorRes (Settings.sav leaves out a value
  that is the default).
* "no_color": Clothes_Comp.Get Color From Material, the colour it returns with an empty Materials for Color.
* "all_start": AppearancePanel's Show Palette call that starts the palette from a colour literal (every worn piece).
* "hair_color": TKA_GameInstance.Get Hair Color, the colour without a saved one.
* "floor_z": where the floor is in Jodi's mesh space: her capsule's half height and her mesh's relative height (Jodi's
  component templates) with the character movement's average floor distance (engine, below).
* "foot_yaw": Jodi_Anim's ModifyBone nodes that turn a bone additively in bone space: [[bone, yaw degrees], ...].
* "feet_scale", "breast_scale", "waist_scale": the scale deltas (last frame less first) of the additive sequences
  Jodi_Anim plays (Female_Feet, Female_Morph_Breasts, Female_Morph_Waist): [[bone, [x, y, z]], ...].
* "breast_factor": Character_Player_Base.Get Boobs Morph For Animation, the factor of Breast Morph Weight.
* "morph_types": the UserDefinedEnum MorphWeightType: {value (str): display name}.
* "fresh_makeup", "missing_makeup": Jodi_Base.Get Makeup Data, the map an empty save gets and the type and list a map
  without that type gets ([type, [names]]).
* "fresh": Makeup_Save's class defaults (Hair Color, Skin Name), the look of a fresh game.
* "makeup_size": the size of Jodi_Base's Makeup Tex (its render target asset, square); "makeup_scale": the factor Render Makeup
  Texture multiplies the rows' rects by; "makeup_clear": the colour Update Makeup Texture Ex clears it to.
* "covering": Character_Player_Base.check clothes covering, the underwear rule: [[type, default row, [Covering values that
  cover it]], ...] in the order the graph checks them (fitting.wardrobe).
* "body_slot": the material slot Character_Player_Base's Body Material is made for (CreateDynamicMaterialInstance's index),
  which the skin's textures go to (fitting.makeup.overrides).

read() takes everything it can; what it cannot read (no game, an asset not there, a graph not understood) gets the
neutral value of NEUTRAL - our own, clearly not the game's - and its reason under "unread" (unread_text() puts the reasons in
one line). Never the game's value from here: there is none in this module."""
import copy
import re

SETTINGS_SAVE = "/Game/Project/Classes/Save/Settings_Save"
MAKEUP_SAVE = "/Game/Project/Classes/Save/Makeup_Save"
CLOTHES_COMP = "/Game/Project/Classes/Misc/Clothes_Comp"
APPEARANCE_PANEL = "/Game/Project/UserInterface/Widgets/AppearancePanel"
GAME_INSTANCE = "/Game/Project/Classes/TKA_GameInstance"
PLAYER_BASE = "/Game/Project/Classes/Character_Player_Base"
JODI = "/Game/Project/Character/Jodi/Jodi"
JODI_BASE = "/Game/Project/Character/Jodi/Jodi_Base"
JODI_ANIM = "/Game/Project/Character/Jodi/Jodi_Anim"
MORPH_WEIGHT_TYPE = "/Game/Project/Clothes/MorphWeightType"
SAVE_KEYS = ("FSR", "DLSS", "Sharpen", "MirrorRes")
# the sequences Jodi_Anim applies additively, by the key their deltas go under (the names of its SequenceEvaluators'
# Sequence imports)
SEQUENCES = {"feet_scale": "Female_Feet", "breast_scale": "Female_Morph_Breasts", "waist_scale": "Female_Morph_Waist"}
# (engine) GameFramework/CharacterMovementComponent.h: MIN_FLOOR_DIST 1.9, MAX_FLOOR_DIST 2.4; the movement keeps the
# capsule between them above the floor and AdjustFloorHeight aims at their mean (CharacterMovementComponent.cpp)
AVG_FLOOR_DIST = (1.9 + 2.4) * 0.5
# our own values where a read fails (none of them is the game's): no upscaler, no sharpening, no mirror size, white
# colours, the floor at the mesh's origin, no foot turn and no additive, no makeup and a 1024 target drawn at scale 1,
# cleared to transparent black, no skin row, no underwear rule (nothing is put on), no body slot (the skin's textures
# are not set)
NEUTRAL = {
    "save_defaults": {"FSR": 0, "DLSS": 0, "Sharpen": 0.0, "MirrorRes": None},
    "no_color": [1.0, 1.0, 1.0, 1.0], "all_start": [1.0, 1.0, 1.0, 1.0], "hair_color": [1.0, 1.0, 1.0, 1.0],
    "floor_z": 0.0, "foot_yaw": [], "feet_scale": [], "breast_scale": [], "waist_scale": [], "breast_factor": 0.0,
    "morph_types": {}, "fresh_makeup": {}, "missing_makeup": None,
    "fresh": {"hair_color": [0.0, 0.0, 0.0, 0.0], "skin": None},
    "makeup_size": [1024, 1024], "makeup_scale": 1.0, "makeup_clear": [0.0, 0.0, 0.0, 0.0],
    "covering": [], "body_slot": None,
}
KEYS = tuple(NEUTRAL)


class Unread(ValueError):
    """A value that could not be read from the install (the message says what and why)."""


def neutral():
    """A copy of NEUTRAL, with every key under "unread" as "no game"."""
    out = copy.deepcopy(NEUTRAL)
    out["unread"] = {k: "no game" for k in KEYS}
    return out


def get(values, key):
    """values[key], NEUTRAL's when values has none (None, or a dict without the key)."""
    v = (values or {}).get(key)
    return copy.deepcopy(NEUTRAL[key]) if v is None and key not in (values or {}) else v


# ---- reading

def _package(src, path):
    try:
        got = src.package(path)
    except Exception as e:                       # GameShaders: NoGame; a pak that cannot be read
        raise Unread("%s: %s" % (path, e)) from None
    if not got:
        raise Unread("%s: not in the game's paks" % path)
    return got[0], got[1]


def _exports(ua, ue, path):
    from tkaread.fitting.props import dump_bytes
    try:
        d = dump_bytes(ua, ue)
    except Exception as e:
        raise Unread("%s: %s: %s" % (path, type(e).__name__, e)) from None
    return {k: v for k, v in d.items() if "props" in v}


def _cdo(src, path):
    """The class default object's properties of a Blueprint class package (Default__<name>_C)."""
    ua, ue = _package(src, path)
    name = "Default__%s_C" % path.rsplit("/", 1)[-1]
    exps = _exports(ua, ue, path)
    if name not in exps:
        raise Unread("%s: no %s" % (path, name))
    return exps[name]["props"] or {}


def _functions(src, path, only):
    from tkaread.formats import kismet
    ua, ue = _package(src, path)
    try:
        got = kismet.functions(ua, ue, only=set(only))
    except kismet.KismetError as e:
        raise Unread("%s: %s" % (path, e)) from None
    for f in only:
        if f not in got:
            raise Unread("%s: no function %s" % (path, f))
    return got


def _one(found, what):
    if len(found) != 1:
        raise Unread("%s: %d found" % (what, len(found)))
    return found[0]


def _color(e, what):
    """[r, g, b, a] of a LinearColor StructConst of four float literals."""
    from tkaread.formats import kismet
    if getattr(e, "op", None) != "StructConst" or e.cls != "LinearColor" or len(e.args) != 4:
        raise Unread("%s: not a LinearColor literal (%r)" % (what, e))
    out = [kismet.const(a) for a in e.args]
    if any(not isinstance(v, (int, float)) or isinstance(v, bool) for v in out):
        raise Unread("%s: not four float literals (%r)" % (what, e))
    return [float(v) for v in out]


def _assigned_color(stmts, var, what):
    """The LinearColor literal a graph assigns to its variable var (exactly one)."""
    from tkaread.formats import kismet
    return _color(_one([e for e in kismet.assigned(stmts, var) if getattr(e, "op", None) == "StructConst"], what), what)


def _rgba(v):
    return [float((v or {}).get(k, 0.0)) for k in "rgba"]


def read_save_defaults(src):
    """{FSR, DLSS, Sharpen, MirrorRes} of Settings_Save's class default object (a property it does not write has its
    type's zero, as UE serializes class defaults)."""
    cdo = _cdo(src, SETTINGS_SAVE)
    out = {}
    for k in SAVE_KEYS:
        v = cdo.get(k, 0.0 if k == "Sharpen" else 0)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise Unread("%s: %s is %r" % (SETTINGS_SAVE, k, v))
        out[k] = float(v) if k == "Sharpen" else int(v)
    return out


def read_no_color(src):
    st = _functions(src, CLOTHES_COMP, ["Get Color From Material"])["Get Color From Material"]
    return _assigned_color(st, "ReturnValue", "Get Color From Material")


def read_hair_color(src):
    st = _functions(src, GAME_INSTANCE, ["Get Hair Color"])["Get Hair Color"]
    return _assigned_color(st, "color", "Get Hair Color")


def read_all_start(src):
    """The colour literal AppearancePanel passes to Show Palette (the palette for every worn piece; the others pass a
    piece's or the hair's colour from a variable)."""
    from tkaread.formats import kismet
    from tkaread.formats.kismet import functions
    ua, ue = _package(src, APPEARANCE_PANEL)
    try:
        fns = functions(ua, ue)
    except kismet.KismetError as e:
        raise Unread("%s: %s" % (APPEARANCE_PANEL, e)) from None
    lits = [a for st in fns.values() for c in kismet.calls(st, "Show Palette") for a in c.args
            if getattr(a, "op", None) == "StructConst"]
    return _color(_one(lits, "Show Palette with a colour literal"), "Show Palette")


def read_makeup_clear(src):
    from tkaread.formats import kismet
    st = _functions(src, JODI_BASE, ["Update Makeup Texture Ex"])["Update Makeup Texture Ex"]
    c = _one(kismet.calls(st, "ClearRenderTarget2D"), "Update Makeup Texture Ex ClearRenderTarget2D")
    return _color(c.args[-1] if c.args else None, "ClearRenderTarget2D")


def read_makeup_scale(src):
    """The float literal assigned to the variable Render Makeup Texture multiplies the rects by (Multiply_Vector2DFloat's
    factor)."""
    from tkaread.formats import kismet
    st = _functions(src, JODI_BASE, ["Render Makeup Texture"])["Render Makeup Texture"]
    names = {kismet.var_name(c.args[1]) for c in kismet.calls(st, "Multiply_Vector2DFloat") if len(c.args) == 2}
    var = _one(sorted(n for n in names if n), "Render Makeup Texture's scale variable")
    v = kismet.const(_one(kismet.assigned(st, var), "Render Makeup Texture %s" % var))
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        raise Unread("Render Makeup Texture: %s is not a literal" % var)
    return float(v)


def read_makeup_size(src):
    """[SizeX, SizeY] of the render target Jodi_Base's Makeup Tex names (its class default)."""
    from uasset_pkg import Package
    from tkaread.fitting import sources
    ua, ue = _package(src, JODI_BASE)
    exps = _exports(ua, ue, JODI_BASE)
    ref = ((exps.get("Default__Jodi_Base_C") or {}).get("props") or {}).get("Makeup Tex")
    try:
        path = sources.ref_path(Package.from_bytes(ua, ue), ref)
    except Exception as e:
        raise Unread("%s: %s: %s" % (JODI_BASE, type(e).__name__, e)) from None
    if not path:
        raise Unread("%s: Makeup Tex names no render target (%r)" % (JODI_BASE, ref))
    rua, rue = _package(src, path)
    rt = [v["props"] for v in _exports(rua, rue, path).values() if v.get("class") == "TextureRenderTarget2D"]
    rt = _one(rt, "%s TextureRenderTarget2D" % path)
    try:
        size = [int(rt["SizeX"]), int(rt["SizeY"])]
    except (KeyError, TypeError, ValueError) as e:
        raise Unread("%s: %s missing" % (path, e)) from None
    if min(size) <= 0 or size[0] != size[1]:
        raise Unread("%s: size %r (a square render target is expected)" % (path, size))
    return size


def read_fresh(src):
    """{"hair_color", "skin"} of Makeup_Save's class default object (unwritten: zero, None)."""
    cdo = _cdo(src, MAKEUP_SAVE)
    skin = cdo.get("Skin Name")
    return {"hair_color": _rgba(cdo.get("Hair Color")), "skin": None if skin in (None, "", "None") else str(skin)}


def read_fresh_makeup(src):
    """(fresh map, [type, names] or None) of Jodi_Base.Get Makeup Data: the map it sets on an empty save (SetMap of name
    keys and Make MakeupDataStructs whose List is a Make Array of names) and the entry Map_Add gives a map that lacks
    the type Map_Contains asks for."""
    from tkaread.formats import kismet
    st = _functions(src, JODI_BASE, ["Get Makeup Data"])["Get Makeup Data"]
    every = list(kismet.walk(st))
    arrays = {}
    for e in every:
        if e.op == "SetArray" and kismet.var_name(e.var):
            vals = [kismet.const(a) for a in e.args]
            if all(isinstance(v, str) for v in vals):
                arrays[kismet.var_name(e.var)] = [str(v) for v in vals]
    lists = {}
    for e in every:
        if e.op == "Let" and getattr(e.var, "op", None) == "StructMemberContext" and \
                str(e.var.prop or "").startswith("List_") and kismet.var_name(e.expr) in arrays:
            lists[kismet.var_name(e.var.expr)] = arrays[kismet.var_name(e.expr)]
    sm = _one([e for e in every if e.op == "SetMap"], "Get Makeup Data SetMap")
    if len(sm.args) % 2:
        raise Unread("Get Makeup Data SetMap: odd argument count")
    fresh = {}
    for k, v in zip(sm.args[::2], sm.args[1::2]):
        key = kismet.const(k)
        if not isinstance(key, str) or kismet.var_name(v) not in lists:
            raise Unread("Get Makeup Data SetMap: %r -> %r" % (k, v))
        fresh[key] = list(lists[kismet.var_name(v)])
    missing = None
    adds = kismet.calls(st, "Map_Add")
    if adds:
        a = _one(adds, "Get Makeup Data Map_Add").args
        if len(a) != 3:
            raise Unread("Get Makeup Data Map_Add: %d arguments" % len(a))
        key = [kismet.const(x) for x in kismet.assigned(st, kismet.var_name(a[1]))] if kismet.var_name(a[1]) else []
        key = _one([k for k in key if isinstance(k, str)], "Get Makeup Data Map_Add key")
        if kismet.var_name(a[2]) not in lists:
            raise Unread("Get Makeup Data Map_Add: its value is not a Make MakeupDataStruct of names")
        missing = [key, list(lists[kismet.var_name(a[2])])]
    return fresh, missing


def read_floor_z(src):
    """Where the floor lies in Jodi's mesh space (cm, Z up): her capsule's bottom is CapsuleHalfHeight below its middle,
    the mesh sits at its relative location's Z (Jodi's templates CollisionCylinder and CharacterMesh0), and the
    character movement keeps the capsule AVG_FLOOR_DIST above the ground."""
    ua, ue = _package(src, JODI)
    exps = _exports(ua, ue, JODI)
    try:
        half = float(exps["CollisionCylinder"]["props"]["CapsuleHalfHeight"])
        mesh_z = float((exps["CharacterMesh0"]["props"].get("RelativeLocation") or {}).get("z", 0.0))
    except (KeyError, TypeError, ValueError) as e:
        raise Unread("%s: the capsule's half height or the mesh template (%s)" % (JODI, e)) from None
    return -half - mesh_z - AVG_FLOOR_DIST


def _natural(name):
    m = re.search(r"_(\d+)$", name)
    return (name[:m.start()] if m else name, int(m.group(1)) if m else 0)


def _anim_nodes(src):
    ua, ue = _package(src, JODI_ANIM)
    cdo = _exports(ua, ue, JODI_ANIM).get("Default__Jodi_Anim_C")
    if cdo is None:
        raise Unread("%s: no Default__Jodi_Anim_C" % JODI_ANIM)
    return ua, ue, cdo["props"] or {}


def read_foot_yaw(src):
    """[[bone, yaw]] of Jodi_Anim's ModifyBone nodes with RotationMode BMM_Additive in BCS_BoneSpace, in node order
    (each turns its own bone; pitch and roll must be 0, the pose turns by yaw only)."""
    _ua, _ue, nodes = _anim_nodes(src)
    out = []
    for name in sorted((n for n in nodes if n.startswith("AnimGraphNode_ModifyBone")), key=_natural):
        n = nodes[name] or {}
        if n.get("RotationMode") != "BMM_Additive" or n.get("RotationSpace") != "BCS_BoneSpace":
            continue
        rot = n.get("Rotation") or {}
        bone = (n.get("BoneToModify") or {}).get("BoneName")
        if not bone or abs(float(rot.get("pitch", 0.0))) > 0 or abs(float(rot.get("roll", 0.0))) > 0:
            raise Unread("%s %s: bone %r rotation %r (only a yaw is made)" % (JODI_ANIM, name, bone, rot))
        out.append([str(bone), float(rot.get("yaw", 0.0))])
    if not out:
        raise Unread("%s: no additive bone-space ModifyBone node" % JODI_ANIM)
    return out


def _baked_additive(a, path):
    """Unread unless the sequence is an additive whose base is its own frame 0 (AdditiveAnimType set, RefPoseType
    ABPT_AnimFrame, RefPoseSeq the sequence itself, RefFrameIndex 0): then its stored scale is already the delta and last
    less first frame is what it adds. A game update that changes this must not yield a wrong delta silently."""
    p = a.props or {}
    ref = str(p.get("RefPoseSeq") or "")
    if not a.additive or p.get("RefPoseType") != "ABPT_AnimFrame" or ref != "export:%s" % a.name \
            or int(p.get("RefFrameIndex") or 0) != 0:
        raise Unread("%s: not an additive on its own frame 0 (%s, %s, %s, frame %s)" % (
            path, getattr(a, "additive_type", None), p.get("RefPoseType"), ref or None, p.get("RefFrameIndex") or 0))


def read_scales(src):
    """{key: [[bone, [dx, dy, dz]]]} of SEQUENCES: per sequence Jodi_Anim evaluates (found by name among its
    SequenceEvaluators' imports), a baked additive on its own frame 0 (_baked_additive), the scale of the last frame
    less the first for each bone it moves (|delta| > 1e-6); its rotations and translations must not move. Unread names
    the first sequence that cannot be read."""
    from uasset_pkg import Package
    from tkaread.fitting import sources
    from tkaread.formats import animseq, skelasset
    ua, ue, nodes = _anim_nodes(src)
    try:
        pkg = Package.from_bytes(ua, ue)
    except Exception as e:
        raise Unread("%s: %s: %s" % (JODI_ANIM, type(e).__name__, e)) from None
    refs = {}
    for n, p in nodes.items():
        seq = (p or {}).get("Sequence") if n.startswith("AnimGraphNode_SequenceEvaluator") else None
        if isinstance(seq, str):
            m = re.match(r"import:(.+) \(AnimSequence\)$", seq)
            if m:
                refs.setdefault(m.group(1), seq)
    out, skeletons = {}, {}
    for key, name in SEQUENCES.items():
        if name not in refs:
            raise Unread("%s: no SequenceEvaluator of %s" % (JODI_ANIM, name))
        path = sources.ref_path(pkg, refs[name])
        try:
            a = animseq.read(*_package(src, path))
        except animseq.AnimError as e:
            raise Unread("%s: %s" % (path, e)) from None
        _baked_additive(a, path)
        if not a.skeleton:
            raise Unread("%s: no skeleton" % path)
        if a.skeleton not in skeletons:
            try:
                skeletons[a.skeleton] = skelasset.read(*_package(src, a.skeleton)).names
            except skelasset.SkeletonError as e:
                raise Unread("%s: %s" % (a.skeleton, e)) from None
        names = skeletons[a.skeleton]
        try:
            first, last = a.frame(0), a.frame(a.num_frames - 1)
        except animseq.AnimError as e:
            raise Unread("%s: %s" % (path, e)) from None
        table = []
        for t, bone in enumerate(a.track_map):
            if first[t][0] != last[t][0] or first[t][1] != last[t][1]:
                raise Unread("%s: track %d moves more than its scale" % (path, t))
            if first[t][2] is None:
                continue
            d = [float(y - x) for x, y in zip(first[t][2], last[t][2])]
            if any(abs(c) > 1e-6 for c in d):
                if not 0 <= bone < len(names):
                    raise Unread("%s: track %d names bone %d" % (path, t, bone))
                table.append([str(names[bone]), d])
        out[key] = table
    return out


def read_breast_factor(src):
    """The float literal Get Boobs Morph For Animation multiplies Breast Morph Weight by."""
    from tkaread.formats import kismet
    fn = "Get Boobs Morph For Animation"
    st = _functions(src, PLAYER_BASE, [fn])[fn]
    got = [kismet.const(a) for c in kismet.calls(st, "Multiply_FloatFloat") if len(c.args) == 2
           for a, b in (c.args, c.args[::-1]) if kismet.var_name(b) == "Breast Morph Weight"]
    v = _one([x for x in got if isinstance(x, float)], "%s factor" % fn)
    return float(v)


def read_covering(src):
    """[[type, default row, [values]], ...] of Character_Player_Base.check clothes covering: the switch on each worn
    piece's Covering (NotEqual_ByteByte of it and a byte literal, then JumpIfNot to the case) whose cases set flags
    (LetBool flag = True up to PopExecutionFlow); after the loop, per flag not set (JumpIfNot flag to the call) a wear
    clothes of type(type, default row) with two name literals. A rule's values are the cases that set its flag. Unread
    when the graph is not of that shape (no switch, a case that sets no flag, a flag without its call)."""
    from tkaread.formats import kismet
    fn = "check clothes covering"
    st = _functions(src, PLAYER_BASE, [fn])[fn]
    at = {s.at: i for i, s in enumerate(st)}

    def covering(e):
        return getattr(e, "op", None) == "Context" and kismet.var_name(getattr(e, "expr", None)) == "Covering"
    cases = {}
    for i, s in enumerate(st):
        e = getattr(s, "expr", None)
        if s.op != "LetBool" or getattr(e, "fn", None) != "NotEqual_ByteByte" or len(e.args) != 2:
            continue
        a, b = e.args
        if not covering(a):
            a, b = b, a
        v = kismet.const(b)
        if not covering(a) or not isinstance(v, int) or isinstance(v, bool):
            continue
        nxt = st[i + 1] if i + 1 < len(st) else None
        if nxt is None or nxt.op != "JumpIfNot" or kismet.var_name(nxt.cond) != kismet.var_name(s.var) \
                or nxt.target not in at:
            raise Unread("%s: the case of Covering %d is not a jump" % (fn, v))
        flags, j = [], at[nxt.target]
        while j < len(st) and st[j].op == "LetBool" and getattr(st[j].expr, "op", None) == "True" \
                and kismet.var_name(st[j].var):
            flags.append(kismet.var_name(st[j].var))
            j += 1
        if not flags or j >= len(st) or st[j].op != "PopExecutionFlow":
            raise Unread("%s: the case of Covering %d sets no flag" % (fn, v))
        cases[v] = flags
    if not cases:
        raise Unread("%s: no switch on Covering" % fn)
    names = {f for fl in cases.values() for f in fl}
    rules = []
    for s in st:
        if s.op != "JumpIfNot" or kismet.var_name(s.cond) not in names:
            continue
        flag = kismet.var_name(s.cond)
        c = st[at[s.target]] if s.target in at else None
        args = [kismet.const(x) for x in getattr(c, "args", None) or []]
        if getattr(c, "fn", None) != "wear clothes of type" or len(args) != 2 or not all(isinstance(x, str) for x in args):
            raise Unread("%s: %s not set leads to no wear clothes of type(name, name)" % (fn, flag))
        rules.append([args[0], args[1], sorted(v for v, fl in cases.items() if flag in fl)])
    if not rules or len({r[0] for r in rules}) != len(rules) or len(rules) != len(names):
        raise Unread("%s: %d flags, %d wear calls" % (fn, len(names), len(rules)))
    return rules


def read_body_slot(src):
    """The int literal Character_Player_Base's Begin Play Ex passes to CreateDynamicMaterialInstance for its Body
    Material (the variable that gets the call's result); exactly one such call."""
    from tkaread.formats import kismet
    fn = "Begin Play Ex"
    found = []
    for st in [_functions(src, PLAYER_BASE, [fn])[fn]]:
        src_vars = {kismet.var_name(x) for x in kismet.assigned(st, "Body Material")} - {None}
        for e in kismet.walk(st):
            if not (getattr(e, "op", "").startswith("Let") and kismet.var_name(getattr(e, "var", None)) in src_vars):
                continue
            for c in kismet.walk(e.expr):
                if getattr(c, "fn", None) == "CreateDynamicMaterialInstance" and getattr(c, "args", None):
                    found.append(kismet.const(c.args[0]))
    v = _one(found, "Body Material's CreateDynamicMaterialInstance")
    if not isinstance(v, int) or isinstance(v, bool) or v < 0:
        raise Unread("Body Material's CreateDynamicMaterialInstance: slot %r is not an int literal" % (v,))
    return v


def read_morph_types(src):
    """{value (str): display name} of the UserDefinedEnum MorphWeightType: its Names (FName, int64) as UEnum::Serialize
    writes them after the tagged properties, and DisplayNameMap (enumerator -> display name)."""
    from uasset_props import clsname, read_summary_bytes
    from tkaread.formats.props import Reader
    ua, ue = _package(src, MORPH_WEIGHT_TYPE)
    try:
        d, names, imps, exps, _total = read_summary_bytes(ua)
        data = d + ue
        for (_on, cls, _sup, _outer, _ssz, soff) in exps:
            if clsname(cls, imps, exps) != "UserDefinedEnum":
                continue
            r = Reader(data, names, imps, exps)
            r.p = soff
            props = r.props()
            r.i32()                                   # bHasGuid flag (UObject::Serialize)
            values = {}
            for _i in range(r.i32()):
                n = str(r.fname())
                values[n.split("::", 1)[-1]] = int(r.i64())
            shown = {str(k): str(v) for k, v in (props.get("DisplayNameMap") or [])}
            return {str(v): shown[n] for n, v in values.items() if n in shown}
    except Exception as e:
        raise Unread("%s: %s: %s" % (MORPH_WEIGHT_TYPE, type(e).__name__, e)) from None
    raise Unread("%s: no UserDefinedEnum" % MORPH_WEIGHT_TYPE)


def _readers():
    return (("save_defaults", read_save_defaults), ("no_color", read_no_color), ("all_start", read_all_start),
            ("hair_color", read_hair_color), ("floor_z", read_floor_z), ("foot_yaw", read_foot_yaw),
            (("feet_scale", "breast_scale", "waist_scale"), read_scales), ("breast_factor", read_breast_factor),
            ("morph_types", read_morph_types), (("fresh_makeup", "missing_makeup"), read_fresh_makeup),
            ("fresh", read_fresh), ("makeup_size", read_makeup_size), ("makeup_scale", read_makeup_scale),
            ("makeup_clear", read_makeup_clear), ("covering", read_covering), ("body_slot", read_body_slot))


def read(src):
    """Every value from the install (src: anything with package(game path) -> (uasset, uexp, ...), GameShaders or
    Sources): {key: value} for every key of KEYS, plus "unread" {key: reason} for those that took NEUTRAL's."""
    out = copy.deepcopy(NEUTRAL)
    unread = {}
    for keys, fn in _readers():
        try:
            got = fn(src)
        except Unread as e:
            for k in (keys if isinstance(keys, tuple) else (keys,)):
                unread[k] = str(e)
            continue
        except Exception as e:                       # a format the readers do not know: said, never the game's value
            for k in (keys if isinstance(keys, tuple) else (keys,)):
                unread[k] = "%s: %s" % (type(e).__name__, e)
            continue
        if isinstance(keys, tuple):
            for k, v in zip(keys, got if not isinstance(got, dict) else [got[k] for k in keys]):
                out[k] = v
        else:
            out[keys] = got
    out["unread"] = unread
    return out


def unread_text(values):
    """The approx text of the values not read (game_values_unread), None when every one was read."""
    u = (values or {}).get("unread")
    if not u:
        return None
    return "not read from your install, our own neutral value used instead: %s" % "; ".join(
        "%s (%s)" % kv for kv in sorted(u.items()))
