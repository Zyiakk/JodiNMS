"""Jodi's look from the player's Makeup.sav (GVAS, Makeup_Save_C), as Jodi_Base reads it: Load Player Makeup, Get Makeup
Data, Change Skin Ex, Update Eyes Style. Only reads: the bytes come in,
nothing is written."""
import os, re, struct
import tkaread.converters  # noqa: F401
import savegame_gvas
from tkaread.fitting import bodystate, plain, sources, tablerows
from tkaread.formats.pak import PakError

_MEMBER = re.compile(r"_\d+_[0-9A-F]{32}$")
# what a fresh game's look and Get Makeup Data's maps are made of is read from the install (fitting.gamevalues "fresh",
# "fresh_makeup", "missing_makeup"); Makeup_Save_C's other values have their type's zero
SKIN_TABLE = "/Game/Project/Tables/SkinTable"
EYE_TABLE = "/Game/Project/Tables/EyeTable"
MAKEUP_TABLE = "/Game/Project/Tables/MakeupTable"
MAKEUP_TYPES = "/Game/Project/Tables/MakeupTypeTable"
JODI_BASE = "/Game/Project/Character/Jodi/Jodi_Base"
# Update Eyes Style: the material slot (Mesh.GetMaterialIndex(name)) and the parameters the EyeTable row sets on its MID
EYE_SLOTS = (("Eye", "Female_Eyes", "IrisTex", "IrisColor"), ("Eyelashes", "Female_Eyelashes", "MainTex", "MainColor"))
# the makeup render target (Jodi_Base: Update Makeup Texture Ex, Render Makeup Texture):
# its size, the factor of the rows' rects and its clear colour are read from the install (fitting.gamevalues
# "makeup_size", "makeup_scale", "makeup_clear")
SKIN_PART = "/Game/Project/Material/SkinPart_Base"   # Begin Play Ex: Material Skin = CreateDynamicMaterialInstance(it)


def _props(data):
    sg = savegame_gvas.loads(bytes(data))
    return {p.name: p for p in sg.props}


def _float(p):
    return struct.unpack_from("<f", p.data, 0)[0] if p is not None and p.type == "FloatProperty" else 0.0


def _names(body):
    n, = struct.unpack_from("<i", body, 0)
    q, out = 4, []
    for _ in range(n):
        s, q = savegame_gvas._fstr(body, q)
        out.append(s)
    return out


def _makeup_map(p):
    if p is None or p.type != "MapProperty" or not isinstance(p.data, (bytes, bytearray)):
        return {}
    body = p.data
    n, = struct.unpack_from("<i", body, 4)
    q, out = 8, {}
    for _ in range(n):
        key, q = savegame_gvas._fstr(body, q)
        members, q = savegame_gvas._read_props(body, q)
        lst = next((m for m in members if _MEMBER.sub("", m.name) == "List" and m.type == "ArrayProperty"), None)
        out[key] = _names(lst.data) if lst is not None else []
    return out


def fresh(values=None):
    """The look of a fresh game: Makeup_Save_C's class defaults (values: fitting.gamevalues, its "fresh"; None: the
    neutral ones), every other value its type's zero."""
    from tkaread.fitting import gamevalues
    f = gamevalues.get(values, "fresh")
    return {"hairstyle": None, "hair_color": list(f["hair_color"]), "skin": f["skin"], "waist": 0.0, "boobs": 0.0,
            "hip": 0.0, "makeup": {}}


def read_makeup(data, values=None):
    """The values of a Makeup.sav (what it does not write: fresh(values)'s); ValueError when it is not one."""
    base = fresh(values)
    try:
        p = _props(data)
        hc = p.get("Hair Color")
        color = list(struct.unpack_from("<4f", hc.data, 0)) if hc is not None and hc.type == "StructProperty" \
            else list(base["hair_color"])
        hs = p.get("Hairstyle Name")
        sk = p.get("Skin Name")
        return {"hairstyle": (hs.data if hs is not None and hs.data not in ("", "None") else None),
                "hair_color": color, "skin": sk.data if sk is not None else base["skin"],
                "waist": _float(p.get("Waist")), "boobs": _float(p.get("Boobs Size")), "hip": _float(p.get("Hip")),
                "makeup": _makeup_map(p.get("Makeup Data"))}
    except (struct.error, IndexError, UnicodeDecodeError, AttributeError, TypeError) as e:
        raise ValueError("not a readable Makeup.sav: %s" % e) from e


def complete(app, values=None):
    """Get Makeup Data: an empty makeup map becomes the fresh one, a map without the type Map_Contains asks for gets its
    list (values: fitting.gamevalues "fresh_makeup", "missing_makeup"; None: the neutral ones - nothing added)."""
    from tkaread.fitting import gamevalues
    out = dict(app)
    if isinstance(app.get("hair_color"), list):
        out["hair_color"] = list(app["hair_color"])           # never the caller's list
    m = {k: list(v) for k, v in (app.get("makeup") or {}).items()}
    if not m:
        m = {k: list(v) for k, v in gamevalues.get(values, "fresh_makeup").items()}
    missing = gamevalues.get(values, "missing_makeup")
    if missing and missing[0] not in m:                         # Map_Contains on the name (FName: the key as given)
        m[missing[0]] = list(missing[1])
    out["makeup"] = m
    return out


def read_fcolor_map(data, prop, label):
    """{name: [r, g, b, a] linear} of a GVAS MapProperty Name -> Color (FColor, bytes B, G, R, A) as the game reads it
    back with Conv_ColorToLinearColor; {} when the save has no such property. The map's data: i32 NumKeysToRemove (a
    saved map writes 0), i32 n, n x (FString key, 4 bytes). ValueError (naming label) when it cannot be read."""
    try:
        p = _props(data).get(prop)
        if p is None or not isinstance(p.data, (bytes, bytearray)):
            return {}
        body = p.data
        removed, n = struct.unpack_from("<ii", body, 0)
        if removed != 0:
            raise ValueError("%s: %d keys to remove, a saved map has none" % (prop, removed))
        q, out = 8, {}
        for _ in range(n):
            key, q = savegame_gvas._fstr(body, q)
            if q + 4 > len(body):
                raise ValueError("%s ends inside an entry" % prop)
            b, g, r, a = body[q:q + 4]; q += 4
            out[key] = list(bodystate.fcolor_to_linear({"r": r, "g": g, "b": b, "a": a}))
        return out
    except (struct.error, IndexError, UnicodeDecodeError, ValueError, AttributeError) as e:
        raise ValueError("not a readable %s: %s" % (label, e)) from e


def read_hair_colors(data):
    """TKAHairstyles.sav's Hair Colors as linear colours (TKA Game Instance.Get Hair Color: Conv_ColorToLinearColor)."""
    return read_fcolor_map(data, "Hair Colors", "TKAHairstyles.sav")


# --- skin, eyes and eyelashes from the tables (Change Skin Ex, Update Eyes Style)

# Load DLC (TKA_GameInstance): the Tables entry and the mod's table merged into each game table (its two maps, SetMap at
# 5 and 289: Skin -> SkinTable / "Mod_SkinTable", Eyes -> EyeTable / "Mod_EyesTable", MakeupType -> MakeupTypeTable /
# "Mod_MakeupTypeTable", Makeup -> MakeupTable / "Mod_MakeupTable", Hairstyle -> HairstyleTable / "Mod_HairstyleTable",
# Hats -> HatsTable / "Mod_HatTable"; fitting.hair reads the last two)
MERGED = {SKIN_TABLE: ("Skin", "Mod_SkinTable"), EYE_TABLE: ("Eyes", "Mod_EyesTable"),
          MAKEUP_TYPES: ("MakeupType", "Mod_MakeupTypeTable"), MAKEUP_TABLE: ("Makeup", "Mod_MakeupTable"),
          "/Game/Project/Hairstyle/HairstyleTable": ("Hairstyle", "Mod_HairstyleTable"),
          "/Game/Project/Clothes/HatsTable": ("Hats", "Mod_HatTable")}
ZERO = [0.0, 0.0, 0.0, 0.0]   # (engine) FLinearColor is zero-constructed (TStructOpsTypeTraits: WithZeroConstructor)


def _package(chain, path):
    from uasset_pkg import Package
    try:
        got = chain.package(path)
        return (got, Package.from_bytes(got[0], got[1])) if got else (None, None)
    except (PakError, NotImplementedError) + tablerows.ERRORS:
        return None, None


def _struct_defaults(chain, path):
    if not path:
        return {}
    try:
        got = chain.package(path)
        found = tablerows.struct_defaults(got[0], got[1]) if got else None
    except (PakError,) + tablerows.ERRORS:
        found = None
    return plain(found) if found else {}


def _table_rows(chain, path):
    """(package, [(row name, props)], row struct path) of a data table, or (None, [], None)."""
    got, pkg = _package(chain, path)
    if not got:
        return None, [], None
    try:
        rows = tablerows.table_rows(got[0], got[1]) or {}
        rs = tablerows.row_struct(got[0], got[1])
    except (NotImplementedError,) + tablerows.ERRORS:
        return None, [], None
    return pkg, list(rows.items()), ((sources.ref_paths(pkg, rs) or [None])[0] if rs else None)


def _refs(pkg, props):
    """The package paths a row's object references name (what loading the table loads with it)."""
    out = set()
    for v in props.values():
        for r in (v if isinstance(v, list) else [v]):
            if isinstance(r, str) and getattr(r, "import_index", 0) < 0:
                out.update(p.lower() for p in sources.ref_paths(pkg, r))
    return out


class _Tables:
    """The game's SkinTable and EyeTable as they are once Load DLC has run: the game's rows (the tables are imports of
    TKA_GameInstance, loaded with it at startup from the paks mounted then, their rows' textures with them), then each
    mod row the table does not have yet, mod by mod in DLC_MainTable's order (MergeDLCTables). The mod tables and what
    they load come from every mounted pak."""

    def __init__(self, game):
        self.game, self.tables, self.early, self.problems, self.paks = game, {}, set(), [], {}

    def rows(self, path):
        """{row name in lower case (FName): (package, {field: value}, row name, early)}; struct defaults under each row
        (UUserDefinedStruct::InitializeStruct copies the default instance, the row's properties are read over it)."""
        if path in self.tables:
            return self.tables[path]
        g = self.game
        out = {}
        pkg, rows, spath = _table_rows(g.startup, path)
        defaults = _struct_defaults(g.startup, spath)
        self.early |= {path.lower()} | ({spath.lower()} if spath else set())
        for name, props in rows:
            out[str(name).lower()] = (pkg, dict(defaults, **plain(props)), str(name), True)
            self.early |= _refs(pkg, props)
        kind, mod_table = MERGED[path]
        for _mod, mpath in g.contributors(kind, mod_table):
            mpkg, mrows, mspath = _table_rows(g.full, mpath)
            if mpkg is None:
                continue
            if (mspath or "").lower() != (spath or "").lower():
                self.problems.append("appearance_row_struct:%s" % mpath)    # AddRow copies with the game's struct
            mdefaults = defaults if (mspath or "").lower() in self.early else _struct_defaults(g.full, mspath)
            for name, props in mrows:
                if str(name).lower() not in out:                             # MergeDLCTables: an existing row stays
                    out[str(name).lower()] = (mpkg, dict(mdefaults, **plain(props)), str(name), False)
        self.tables[path] = out
        return out

    def resolve(self, path, early):
        """The package path when the game loads a package there (None: a null reference). early: loaded at startup
        (with the game's tables), else when Load DLC or the level loads it. A package the startup paks have and a pak
        mounted by Load DLC replaces is reported (appearance_load_order): which one the game holds depends on whether
        something loaded it before Load DLC; the replacement is shown then."""
        g = self.game
        if early or path.lower() in self.early:
            chain = g.startup
        else:
            chain = g.full
            first = g.startup.where(path)
            if first is not None and first != g.full.where(path):
                code = "appearance_load_order:%s" % path
                if code not in self.problems:
                    self.problems.append(code)
        if chain.where(path) is None:
            return None
        self.paks[path] = chain.files(path)
        return path

    def texture(self, pkg, ref, early):
        p = (sources.ref_paths(pkg, ref) or [None])[0] if ref else None
        return self.resolve(p, early) if p else None

    def black(self):
        """texDefault_Black as Jodi_Base imports it (Update Eyes Style: obj:texDefault_Black); None when Jodi_Base or the
        texture is not there. Jodi_Base loads with the level, after Load DLC."""
        from uasset_pkg import Package
        got = self.game.full.package(JODI_BASE)
        if not got:
            return None
        try:
            pkg = Package.from_bytes(got[0], got[1])
        except (ValueError, IndexError, NotImplementedError, struct.error, UnicodeDecodeError):
            return None
        for k, im in enumerate(pkg.imports):
            if im.object_name == "texDefault_Black" and im.class_name == "Texture2D":
                p = sources.import_path(pkg, -(k + 1))
                return self.resolve(p, False) if p else None
        return None

    def default_texture(self, param):
        """The default of a texture parameter of SkinPart_Base (its CachedExpressionData) as the game resolves it, or
        None. SkinPart_Base is loaded with Jodi_Base (an import of it), after Load DLC."""
        from tkaread.fitting.props import dump_bytes
        from tkaread.fitting import material
        got, pkg = _package(self.game.full, SKIN_PART)
        if not got:
            return None
        try:
            ents = dump_bytes(got[0], got[1]).values()
        except (ValueError, IndexError, KeyError, NotImplementedError, struct.error, UnicodeDecodeError):
            return None
        props = next((e["props"] for e in ents if e.get("class") == "Material" and "props" in e), None)
        ref = material.defaults(props)["textures"].get(param) if props else None
        return self.texture(pkg, ref, False) if ref else None


def _color(v):
    return [float(v.get(k, 0.0)) for k in "rgba"] if isinstance(v, dict) else None


def _rect(v):
    return tuple(float(v.get(k, 0.0)) for k in "xyzw") if isinstance(v, dict) else (0.0, 0.0, 0.0, 0.0)


def _load(t):
    """(type order, rows, EyeTable types) of a _Tables; rows by their own name: {"texture": package path or None (null,
    or no pak has it), "screen": [ScreenRect], "uv": [UVRect]}."""
    order, eye = [], set()
    for _k, (_pkg, r, name, _early) in t.rows(MAKEUP_TYPES).items():
        order.append(name)
        if r.get("EyeTable"):
            eye.add(name)
    rows = {}
    for _k, (pkg, r, name, early) in t.rows(MAKEUP_TABLE).items():
        rows[name] = {"texture": t.texture(pkg, r.get("Texture_d"), early),
                      "screen": [_rect(v) for v in r.get("ScreenRect") or []],
                      "uv": [_rect(v) for v in r.get("UVRect") or []]}
    return order, rows, eye


def load_tables(game):
    """MakeupTypeTable's row names in table order, MakeupTable's rows and the types MakeupTypeTable marks EyeTable (their
    names are EyeTable rows), as Load DLC leaves the tables (game: mounts.Game) -> (type_order, rows, eye_types)."""
    return _load(_Tables(game))


def draws(type_order, table, app, problems=None, eye_types=(), scale=None):
    """Render Makeup Texture: per makeup type in MakeupTypeTable row order, per name in the save's list, the MakeupTable
    row's Texture_d drawn into each ScreenRect * scale (its factor, fitting.gamevalues "makeup_scale"; None: the neutral
    one); UV from UVRect[i] when it has one, else the running uv, which starts
    at (0, 0, 1, 1) per entry and becomes (1, 0, 1, 1) when rect 1 has no UVRect (and stays so for the rects after it):
    the jump to 2227 comes before the draw, so rect 1 is drawn with it (bytecode 1303-2399). K2_DrawMaterial draws only a
    size above 0 in both. Map keys and row names are FNames (no case). A name without a row is skipped
    (GetDataTableRowFromName fails), problem appearance_row_missing:MakeupTable:<name> - not for eye_types, whose names
    are EyeTable rows (Update Eyes Style reports those). -> [{"texture", "pos": (x, y), "size": (w, h), "uv": (u, v, du,
    dv)}] in the target's pixels."""
    from tkaread.fitting import gamevalues
    k = float(scale if scale is not None else gamevalues.NEUTRAL["makeup_scale"])
    out = []
    lists = {str(k).lower(): v for k, v in ((app or {}).get("makeup") or {}).items()}
    rows = {str(k).lower(): v for k, v in (table or {}).items()}
    quiet = {str(k).lower() for k in eye_types or ()}
    for kind in type_order:
        for name in lists.get(str(kind).lower()) or []:
            row = rows.get(str(name).lower())
            if row is None:
                if problems is not None and str(kind).lower() not in quiet:
                    problems.append("appearance_row_missing:MakeupTable:%s" % name)
                continue
            uv = (0.0, 0.0, 1.0, 1.0)
            for i, (x, y, z, w) in enumerate(row["screen"]):
                if i < len(row["uv"]):
                    uv = tuple(row["uv"][i])
                elif i == 1:
                    uv = (1.0, 0.0, 1.0, 1.0)
                if z * k > 0 and w * k > 0:
                    out.append({"texture": row["texture"], "pos": (x * k, y * k), "size": (z * k, w * k),
                                "uv": uv})
    return out


def _makeup(t, app, scale=None):
    """(draws with texture package paths, problems) of a look: a row whose Texture_d is null or not in a pak draws
    SkinPart_Base's own MainTex (the MID's parameter set to null falls back to its parent's, engine), and is reported and
    left out when that is not there either."""
    order, rows, eye = _load(t)
    lists = {str(k).lower(): v for k, v in ((app or {}).get("makeup") or {}).items()}
    used = {str(n).lower() for k in order for n in lists.get(str(k).lower()) or []}
    null = [n for n, r in rows.items() if r["texture"] is None and n.lower() in used]
    problems = []
    if null:
        default = t.default_texture("MainTex")
        for n in null:
            if default is None:
                problems.append("makeup_default_texture_missing:%s" % n)
            else:
                rows[n] = dict(rows[n], texture=default)
    got = draws(order, rows, app, problems, eye, scale)
    return [d for d in got if d["texture"] is not None], problems


def overrides(game, app, values=None):
    """The parameters Jodi_Base sets on the body's material instances for this look (app: complete()'s output), with the
    tables as the game has them after Load DLC (game: mounts.Game; None without a game: nothing set, nothing to report):
    {"slots": {slot index or slot name: {"textures": {param: package path}, "vectors": {param: [r, g, b, a]}}},
    "problems": [code], "paks": {texture package: [local pak of its .uasset, .uexp, .ubulk]}}. A texture parameter the
    game would set to null (no texture there) is left out: a null texture parameter keeps the material's own value
    (engine, FMaterialInstanceResource::GetTextureValue). values: fitting.gamevalues (its "makeup_scale" for the
    makeup's draws)."""
    from tkaread.fitting import gamevalues
    if game is None:
        return {"slots": {}, "problems": [], "paks": {}, "makeup": [], "makeup_problems": []}
    t = _Tables(game)
    slots, problems = {}, []
    skin = app.get("skin")
    row = t.rows(SKIN_TABLE).get(str(skin).lower()) if skin else None
    if row is None:                              # Change Skin Ex: no row, Change Skin Textures is not called
        problems.append("appearance_row_missing:SkinTable:%s" % skin)
    else:
        pkg, r, _n, early = row
        tex = {}
        for param, field in (("MainTex", "diffusetexture"), ("NormalTex", "normaltexture")):
            p = t.texture(pkg, r.get(field), early)
            if p:
                tex[param] = p
        body = gamevalues.get(values, "body_slot")        # Body Material's slot, read from the install
        if body is not None:                     # not read: the skin's textures are not set (game_values_unread says so)
            slots[body] = {"textures": tex, "vectors": {}}
    m = {str(k).lower(): v for k, v in (app.get("makeup") or {}).items()}      # FName keys: without case
    black = False
    for kind, slot, tex_param, color_param in EYE_SLOTS:
        if kind.lower() not in m:                # Map_Find fails: the package's material stays
            continue
        names = m[kind.lower()] or []
        if not names:                            # Array_Get(List, 0) of an empty list: None, no row
            continue
        row = t.rows(EYE_TABLE).get(str(names[0]).lower())
        if row is None:
            problems.append("appearance_row_missing:EyeTable:%s" % names[0])
            continue
        if black is False:
            black = t.black()
        pkg, r, _n, early = row
        tex = {}
        p = t.texture(pkg, r.get("MainTex"), early)
        if p:
            tex[tex_param] = p
        # SetVectorParameterValue(row.Color) whatever the row holds: without a value the zero-constructed colour
        vec = {color_param: _color(r.get("Color")) or list(ZERO)}
        e = t.texture(pkg, r.get("EmissiveTex"), early) or black     # IsValid(EmissiveTex) ? it : texDefault_Black
        if e:
            tex["EmissiveTex"] = e
        slots[slot] = {"textures": tex, "vectors": vec}
    from tkaread.fitting import gamevalues
    drawn, makeup_problems = _makeup(t, app, gamevalues.get(values, "makeup_scale"))
    problems += t.problems
    problems += [c for c in game.problems if c not in problems]
    problems += ["appearance_pak_unreadable:%s" % os.path.basename(p) for p in sorted(game.unreadable)]
    used = {p for s in slots.values() for p in s["textures"].values()} | {d["texture"] for d in drawn}
    return {"slots": slots, "problems": problems, "paks": {p: f for p, f in t.paks.items() if p in used},
            "makeup": drawn, "makeup_problems": makeup_problems}


# ---- the canvas draw: what DrawMaterialToRenderTarget's FCanvas gives SkinPart_Base's shaders. A tile is
# an FCanvasTileRendererItem drawn by DrawTileMesh ((engine) Runtime/Renderer/Private/Renderer.cpp:104-245) with its
# FTileVertexFactory, an FLocalVertexFactory (Runtime/Engine/Private/TileRendering.cpp:27-45): the base pass of a
# translucent material on that vertex factory, the canvas's own view, the identity primitive.
CANVAS_VERTEX_FACTORY = "FLocalVertexFactory"
TILE_INDICES = (0, 1, 2, 2, 1, 3)              # TileRendering.cpp:100-105
# SetVertexTangents(FVector(1, 0, 0), FVector(0, 1, 0), FVector(0, 0, 1)) (TileRendering.cpp:144-145) as FPackedNormal
# (RenderCore/Public/PackedNormal.h:96-110: round(v * 127), TangentZ.w the basis determinant's sign: 127)
TILE_TANGENT_X, TILE_TANGENT_Z = (127, 0, 0, 127), (0, 0, 127, 127)
TILE_COLOR = (255, 255, 255, 255)              # FCanvasTileItem's default Color, FLinearColor::White


def canvas_projection(size):
    """FCanvas::CalcBaseTransform2D(size, size) ((engine) Runtime/Engine/Private/UserInterface/Canvas.cpp:303-318; the
    DPI scale of a render target 1, AdjustProjectionMatrixForRHI without effect on D3D, GMinClipZ 0): the canvas view's
    ProjectionMatrix (UE rows), its ViewOrigin 0 and ViewRotationMatrix the identity (TileRendering.cpp:217-224)."""
    s = float(max(int(size), 1))
    return [[2.0 / s, 0.0, 0.0, 0.0], [0.0, -2.0 / s, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [-1.0, 1.0, 0.0, 1.0]]


def tile_vertices(draw):
    """[(position (x, y, 0), uv)] of a draw's four tile vertices as InitTileMesh makes them without the vertical axis
    switch (TileRendering.cpp:129-137; D3D needs none): K2_DrawMaterial's FCanvasTileItem at pos, size, uv (u, v, du,
    dv) (Canvas.cpp 2000-2013)."""
    (x, y), (sx, sy), (u, v, su, sv) = draw["pos"], draw["size"], draw["uv"]
    return [((x + sx, y, 0.0), (u + su, v)), ((x, y, 0.0), (u, v)), ((x + sx, y + sy, 0.0), (u + su, v + sv)),
            ((x, y + sy, 0.0), (u, v + sv))]


PRIMITIVE_DATA_FLOAT4S = 36                    # FPrimitiveSceneShaderData::PrimitiveDataStrideInFloat4s (engine)


def identity_primitive_scene_data():
    """The 36 float4 of View.PrimitiveSceneData's primitive 0 that DrawTileMesh uploads (GTilePrimitiveBuffer from
    GIdentityPrimitiveUniformBuffer with LightmapDataIndex 0, Renderer.cpp:140-160), laid out as
    FPrimitiveSceneShaderData::Setup does ((engine) Runtime/Engine/Private/PrimitiveUniformShaderParameters.cpp:100-157)
    with GetIdentityPrimitiveParameters (Engine/Public/PrimitiveUniformShaderParameters.h:169-192, :49-128): identity
    transforms, zero bounds, decals received, no capsule, contact shadow (PerObjectGBufferData 1/3), DrawsVelocity 1,
    lighting channel 0 (mask 1), LPV bias 1, ObjectOrientation the Z axis as an FVector4 (w 1), no custom data. ->
    [float or ("u", int) per word] (the int words are stored as their bits)."""
    ident = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    w = ident + [1.0, 1.0, 1.0, 1.0] + [0.0, 0.0, 0.0, 0.0] + ident * 3
    w += [0.0, 0.0, 0.0, 0.0]                  # ActorWorldPosition, UseSingleSampleShadowFromStationaryLights
    w += [0.0, 0.0, 0.0, 1.0]                  # ObjectBounds, LpvBiasMultiplier
    w += [1.0, 1.0 / 3.0, 0.0, 1.0]            # DecalReceiverMask, PerObjectGBufferData, volumetric lightmap, velocity
    w += [0.0, 0.0, 1.0, 1.0]                  # ObjectOrientation
    w += [1.0, 1.0, 1.0, 0.0]                  # NonUniformScale
    w += [0.0, 0.0, 0.0, ("u", 1)]             # LocalObjectBoundsMin, LightingChannelMask
    w += [0.0, 0.0, 0.0, ("u", 0)]             # LocalObjectBoundsMax, LightmapDataIndex
    w += [0.0, 0.0, 0.0, ("u", 0)]             # PreSkinnedLocalBoundsMin, SingleCaptureIndex
    w += [0.0, 0.0, 0.0, ("u", 0)]             # PreSkinnedLocalBoundsMax, OutputVelocity
    w += [0.0] * 4 * (PRIMITIVE_DATA_FLOAT4S - 27)
    return w


def canvas_buffer_size(display, fraction):
    """The scene render targets' buffer size the canvas's FViewInfo takes (FViewInfo::SetupUniformBufferParameters,
    (engine) Runtime/Renderer/Private/SceneRendering.cpp:1169-1180: SceneContext.GetBufferSizeXY()): with
    r.SceneRenderTargetResizeMethod 0 (PostProcess/SceneRenderTargets.cpp:59-67, :450-452) the last rendered family's
    desired size, taken as the main view's - the view (display {"width", "height"}) at the resolution
    fraction (None: 1), each side rounded up (ApplyResolutionFraction, SceneRendering.cpp:2359-2370), quantized to
    multiples of 4 (QuantizeSceneBufferSize, RenderCore/Private/RenderUtils.cpp:1480-1490). -> (x, y)"""
    import math
    f = 1.0 if fraction is None else float(fraction)
    w, h = (max(1, math.ceil(int(display[k]) * f)) for k in ("width", "height"))
    return ((w + 3) & ~3, (h + 3) & ~3)


def canvas_view_rect(size, buffer):
    """The View members SetupViewRectUniformBufferParameters sets for the canvas's view rect (0, 0, size, size) in a
    buffer of buffer (x, y) ((engine) Runtime/Engine/Private/SceneView.cpp:2283-2314; GProjectionSignY 1 on D3D)."""
    bx, by = float(buffer[0]), float(buffer[1])
    s = float(size)
    return {"ViewRectMin": (0.0, 0.0, 0.0, 0.0), "ViewSizeAndInvSize": (s, s, 1.0 / s, 1.0 / s),
            "ScreenPositionScaleBias": (s * (1.0 / bx) / 2.0, s * (1.0 / by) / -2.0, (s / 2.0) * (1.0 / by),
                                        (s / 2.0) * (1.0 / bx)),
            "BufferSizeAndInvSize": (bx, by, 1.0 / bx, 1.0 / by),
            "BufferBilinearUVMinMax": ((1.0 / bx) * 0.5, (1.0 / by) * 0.5, (1.0 / bx) * (s - 0.5), (1.0 / by) * (s - 0.5))}
