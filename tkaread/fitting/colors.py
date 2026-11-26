"""Colour of ColorAdjustable pieces as Clothes_Comp sets it. Wear, for every
material slot i of a piece with ColorAdjustable whose slot name does not contain "FixedColor" (case-sensitive):

    own = data.Mesh.GetMaterials()[i]           ; the mesh's material, not the row's override
    if HasScalarParamInMaterial(own, "Damage"): MID = CreateDynamicMaterialInstance(i); HasColorParamInMaterial(MID, "MainColor")
    else: HasColorParamInMaterial(own, "MainColor") -> MID = CreateDynamicMaterialInstance(i)
    -> the MID (made of the slot's current material: the override when the row has one) goes into "Materials for Color"

HasColorParamInMaterial (McoreFunctionLibrary, native) is UMaterialInterface::GetVectorParameterValue: the instance's own
values, then up the parents to the Material's CachedExpressionData, so a parent's default counts. Default Color = Get
Color From Material: the first MID's K2_GetVectorParameterValue("MainColor") (FLinearColor(0, 0, 0) when it has none),
the colour literal of its graph when the list is empty (read from the install: fitting.gamevalues "no_color", filled in
by fill_no_color). Player.Get Clothes Color(row name) found -> Change Color(c): every MID of the
list gets SetVectorParameterValue("MainColor", c); not found: nothing is set, each slot keeps its material's colour.
Restore Clothes Color takes the saved colour away and sets Default Color on all of them. The saved colours are
Player_Save_C's Clothes Colors in TKAPlayer.sav (Map Name -> Color, FColor through Conv_LinearColorToColor(c, sRGB) when
saved, Conv_ColorToLinearColor when loaded). These readers never write a colour back to the game."""
PARAM = "MainColor"
DAMAGE = "Damage"
FIXED = "FixedColor"
# the palette for every worn piece starts from AppearancePanel's colour literal: fitting.gamevalues "all_start"
NOT_FOUND = [0.0, 0.0, 0.0, 1.0]   # K2_GetVectorParameterValue: Result(0, 0, 0) (engine), A defaults to 1
# PaletteUI / Paletter: a hue x saturation field and a lightness bar, HSVToRGB(360 x, y, lightness, 1); alpha stays 1
UI = {"mode": "free", "model": "hsv", "hue": [0.0, 360.0], "saturation": [0.0, 1.0], "value": [0.0, 1.0], "alpha": 1.0}
SAVE_FILE = "TKAPlayer.sav"        # Functions.Get Player Save Slot Name: "TKAPlayer"
SAVE_CLASS = "/Game/Project/Classes/Save/Player_Save.Player_Save_C"
SAVE_PROP = "Clothes Colors"


def _find(table, name):
    """The value of an FName key (no case) in a dict, None when absent."""
    if not isinstance(table, dict):
        return None
    if name in table:
        return table[name]
    low = name.lower()
    return next((v for k, v in table.items() if str(k).lower() == low), None)


def _has(mat, kind, name):
    return isinstance(mat, dict) and _find(mat.get(kind) or {}, name) is not None


def rgba(v):
    """[r, g, b, a] floats of a colour given as a list or as {r, g, b, a} (a missing a is 1, as FLinearColor's)."""
    if isinstance(v, dict):
        return [float(v.get(k, 1.0 if k == "a" else 0.0)) for k in "rgba"]
    v = [float(x) for x in v]
    return v + [1.0] * (4 - len(v)) if len(v) < 4 else v[:4]


def color_slots(materials, slot_names=None, own=None):
    """The slots whose MID goes into Materials for Color. materials: the slots' current materials ({"vectors",
    "scalars"} or None), slot_names: the mesh's slot names, own: the mesh's own materials (default: materials)."""
    out = []
    for i, cur in enumerate(materials or []):
        name = str(slot_names[i]) if slot_names and i < len(slot_names) and slot_names[i] is not None else ""
        if FIXED in name:
            continue
        mine = own[i] if own is not None and i < len(own) else cur
        asked = cur if _has(mine, "scalars", DAMAGE) else mine
        if cur is not None and _has(asked, "vectors", PARAM):
            out.append(i)
    return out


def default_color(materials, slots):
    """Get Color From Material: MainColor of the first slot of the list (its current material); None without one (the
    graph's own colour then, which fill_no_color puts in from the install)."""
    if not slots:
        return None
    v = _find((materials[slots[0]] or {}).get("vectors") or {}, PARAM)
    return rgba(v) if v is not None else list(NOT_FOUND)


def fill_no_color(pieces, no_color):
    """Default Color of the ColorAdjustable pieces without a colour slot (Materials for Color empty): Get Color From
    Material's own colour, no_color (fitting.gamevalues "no_color"); pieces: dicts with "color_adjustable" (or without it:
    then adjustable) and "default_color", changed in place."""
    for it in pieces:
        if it.get("default_color") is None and it.get("color_adjustable", True) and not it.get("color_slots"):
            it["default_color"] = list(no_color)
    return pieces


def saved_color(saved, row):
    """The colour Clothes Colors keeps for a row name (Map_Find on FName keys: no case), None when it has none."""
    c = _find(saved or {}, str(row))
    return rgba(c) if c is not None else None


def start_colors(items, saved):
    """{piece id: colour} of the ColorAdjustable pieces: the saved colour of the row, else Default Color (what the
    piece's Color is after Wear)."""
    out = {}
    for it in items:
        if not it.get("color_adjustable"):
            continue
        c = saved_color(saved, it.get("row"))
        out[it["id"]] = c if c is not None else it.get("default_color")
    return {k: v for k, v in out.items() if v is not None}


def read_clothes_colors(data):
    """{row name: [r, g, b, a] linear} of TKAPlayer.sav's Clothes Colors (Apply Player Data: Conv_ColorToLinearColor of
    each FColor); {} when the save has no such map. ValueError when the file cannot be read."""
    from tkaread.fitting import makeup
    return makeup.read_fcolor_map(data, SAVE_PROP, SAVE_FILE)


def hsv_to_linear(h, s, v, a=1.0):
    """FLinearColor(H, S, V, A).HSVToLinearRGB() (engine), what Paletter's HSVToRGB gives Change Color."""
    h, s, v = float(h), float(s), float(v)
    q = h / 60.0
    fl = float(int(q // 1))
    frac = q - fl
    vals = (v, v * (1.0 - s), v * (1.0 - frac * s), v * (1.0 - (1.0 - frac) * s))
    sw = ((0, 3, 1), (2, 0, 1), (1, 0, 3), (1, 2, 0), (3, 1, 0), (0, 1, 2))[int(fl) % 6]
    return [vals[sw[0]], vals[sw[1]], vals[sw[2]], float(a)]


def linear_to_hsv(c):
    """(H 0-360, S, V) of FLinearColor::LinearRGBToHSV (engine), what Init Paletter starts the field and bar from."""
    r, g, b = (float(x) for x in rgba(c)[:3])
    mx, mn = max(r, g, b), min(r, g, b)
    rng = mx - mn
    if mx == mn:
        h = 0.0
    elif mx == r:
        h = ((g - b) / rng * 60.0 + 360.0) % 360.0
    elif mx == g:
        h = (b - r) / rng * 60.0 + 120.0
    else:
        h = (r - g) / rng * 60.0 + 240.0
    return h, (0.0 if mx == 0.0 else rng / mx), mx


def params(path, src, memo, misread=None):
    """{"vectors", "scalars"} of a material package as GetVectorParameterValue / GetScalarParameterValue find them (the
    chain from the instance up to the Material's defaults, material.collect); None when the package is not there."""
    from tkaread.fitting import material
    if not path:
        return None
    key = ("colors", path)
    if ("misread", path) in memo and misread is not None:
        misread.extend(memo[("misread", path)])
    if key not in memo:
        names, bad = [], []
        chain, _paths = material.material_chain(path, src, memo, names, bad)
        memo[("misread", path)] = bad
        if misread is not None:
            misread.extend(bad)
        if not chain:
            memo[key] = None
        else:
            p = material.collect(chain, names[-1] if names else None)
            memo[key] = {"vectors": p["vectors"], "scalars": p["scalars"]}
    return memo[key]


def piece(src, own_paths, current_paths, slot_names, memo, misread=None):
    """(color_slots, default_color) of a ColorAdjustable piece from its slots' material packages; misread: a list that
    gets the material packages whose properties were misread (formats.props)."""
    own = [params(p, src, memo, misread) for p in own_paths]
    cur = [params(p, src, memo, misread) for p in current_paths]
    slots = color_slots(cur, slot_names, own)
    return slots, default_color(cur, slots)
