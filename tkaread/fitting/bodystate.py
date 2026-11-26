"""The state of Jodi's body that the worn pieces, the save game and the pose leave, as the game makes it.
Character_Player_Base.update body mask:

    mask = (1, 1, 1, 1); for each worn piece: mask.c = min(FLinearColor(piece.BodyMask).c, mask.c)
    Body Material.MaskThreshold = mask; Mesh.SetMorphTarget("Nipple", mask.R < 1 ? 1 : 0)

FLinearColor(FColor) (engine): R, G, B through sRGBToLinearTable, A / 255. A row that does not write BodyMask has the
row struct's default (fitting.items; the game's ClothesStruct says (255, 255, 255, 255)); None - the struct could not be
read - adds nothing. The threshold is MaskThreshold as a whole: Skin_Jodi's pixel shader compares RGB against its .rgb
and alpha against its .a."""


from tkaread.fitting import morph


def srgb_to_linear(c8):
    c = max(0, min(255, int(c8))) / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def fcolor_to_linear(c):
    if not isinstance(c, dict):
        return (1.0, 1.0, 1.0, 1.0)
    return (srgb_to_linear(c.get("r", 255)), srgb_to_linear(c.get("g", 255)), srgb_to_linear(c.get("b", 255)),
            max(0, min(255, int(c.get("a", 255)))) / 255.0)


def mask_threshold(masks):
    t = [1.0, 1.0, 1.0, 1.0]
    for m in masks:
        if m is None:
            continue
        lin = fcolor_to_linear(m)
        t = [min(a, b) for a, b in zip(lin, t)]
    return tuple(t)


def nipple(threshold):
    return 1.0 if threshold[0] < 1.0 else 0.0


def evaluate(worn, types=None, appearance=None, curves=None, values=None):
    """worn: the pieces (dicts from fitting.items) in the order put on; types: ClothesTypeTable rules by slot
    (wardrobe.types_from_table); appearance: the save game's look (makeup.load: "boobs", "waist"), None: zeros.

    update body mask also does, for each worn piece of MorphWeightType Breast (wardrobe.BREAST_TYPE, the slot's
    "MorphWeightName"): breast weight = FMax(MorphWeight, breast weight) from 0, and SetMorphTarget("Breast_Adjust", Get
    Boobs Size()) on the piece itself; then Change Breast Constraint Profile(breast weight) sets Breast Morph Weight.
    Jodi_Anim's Update Blend Amount: the breasts' alpha Get Boobs Morph For Animation() = Boobs Size - factor * Breast
    Morph Weight (values: fitting.gamevalues, its "breast_factor"; None: the neutral one), the waist's Get Waist Adjust()
    = Waist.

    curves: the pose's morph target curves. (engine) The anim instance's curves reach the
    mesh first (UpdateCurvesPostEvaluation -> ApplyAnimationCurvesToComponent), then what SetMorphTarget left
    (UpdateMorphTargetOverrideCurves) replaces them by name; SetMorphTarget(..., bRemoveZeroWeight = true) keeps no entry
    for |w| <= morph.REMOVE_WEIGHT, so such a weight leaves a curve of the same name as it is. A piece takes the body's
    curves and set weights by name the same way (UpdateSlaveComponent: RefreshCurves, then the master's set weights)."""
    t = mask_threshold([w.get("body_mask") for w in worn])
    app = appearance or {}
    from tkaread.fitting import gamevalues, wardrobe
    slot_type = {str(k).lower(): (v or {}).get("MorphWeightName") for k, v in (types or {}).items()}
    breast = [w for w in worn if slot_type.get(str(w.get("slot", "")).lower()) == wardrobe.BREAST_TYPE]
    bmw = 0.0
    for w in breast:
        heel = list(w.get("heel") or [])
        bmw = max(float((heel[2] if len(heel) > 2 else None) or 0.0), bmw)
    boobs = float(app.get("boobs") or 0.0)
    body = {str(k): float(v) for k, v in (curves or {}).items()}
    for name, w in (("Nipple", nipple(t)),):         # Mesh.SetMorphTarget("Nipple", ..., true)
        if abs(w) > morph.REMOVE_WEIGHT or name not in body:
            body[name] = w
    return {"threshold": list(t), "body_morphs": body,
            "own_morphs": {w["id"]: {"Breast_Adjust": boobs} for w in breast},
            "breast_morph_weight": bmw,
            "alphas": {"boobs": boobs - float(gamevalues.get(values, "breast_factor")) * bmw,
                       "waist": float(app.get("waist") or 0.0)}}
