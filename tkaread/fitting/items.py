"""Wearable pieces of a clothes mod: the rows of its ClothesStruct tables with the mesh, icon and material slots resolved to
package paths (mod first, then the game) and the findings that stop or blur a fitting. heel: the row's HeelHeight,
Thickness and MorphWeight (what Clothes_Comp gives the player for a slot of MorphWeightType 2). body_mask: the row's
BodyMask, or the row struct's default when the row does not write one (the game's DataTable starts each row from the
struct's default instance; tablerows.struct_defaults)."""
import struct
import tkaread.converters  # noqa: F401
from uasset_pkg import Package
from tkaread.fitting.props import dump_bytes
from tkaread.fitting import log, plain, sources, tablerows
from tkaread.formats import skelmesh
from tkaread.formats.pak import PakError

JODI = "/Game/Project/Character/Jodi/Body/Female"
TYPES = "/Game/Project/Clothes/ClothesTypeTable"
SAMPLE = "/Game/TKA_Workshop_ClothesSample/Mod_ClothesTable"
CLOTHES_STRUCT = "/Game/Project/Clothes/ClothesStruct"   # the row struct when a table's RowStruct cannot be resolved
COMPOSITE = "/Game/Project/Clothes/com_ClothesTable"     # what Wear The Clothes looks rows up in (CompositeDataTable)
GAME_STATE = "/Game/Project/Classes/GameMode/TKA_GameState_Base"
# what a damaged or foreign package raises while dump_bytes / Package read it
READ_ERRORS = (ValueError, IndexError, KeyError, NotImplementedError, struct.error, UnicodeDecodeError)


def clothes_tables(facts):
    """Paths of the tables with the ClothesStruct row type: those of the mod's own folder if it has any, else all but the
    workshop sample's."""
    found = sorted(p for p, t in (facts.get("tables") or {}).items() if t.get("struct") == "ClothesStruct")
    own = facts.get("own_folder")
    mine = [p for p in found if own and p.startswith("/Game/Mod/%s/" % own)]
    return mine or [p for p in found if p != SAMPLE]


def _text(v):
    return v.get("text") if isinstance(v, dict) else v


def _number(v):
    try:
        return float(v or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _table(path, src):
    """(package, rows with index-keeping references or None, RowStruct reference or None) of a clothes table; (None, None,
    None) if it cannot be read."""
    try:
        got = src.package(path)
    except PakError:
        return None, None, None
    if not got:
        return None, None, None
    try:
        pkg = Package.from_bytes(got[0], got[1])
    except (ValueError, IndexError, NotImplementedError, struct.error):
        return None, None, None
    try:
        rows = tablerows.table_rows(got[0], got[1])
        row_struct = tablerows.row_struct(got[0], got[1])
    except tablerows.ERRORS:
        rows, row_struct = None, None
    return pkg, rows, row_struct


def _struct_defaults(src, path):
    """{member: value} (plain names) of the default instance of a row struct package, {} when it is nowhere or cannot be
    read (logged): what the game puts in a member a row does not write."""
    try:
        got = src.package(path) if path else None
        found = tablerows.struct_defaults(got[0], got[1]) if got else None
    except (PakError,) + tablerows.ERRORS as e:
        log("fitting: row struct %s cannot be read (%s: %s); rows without BodyMask add nothing"
            % (path, type(e).__name__, e))
        return {}
    if found is None:
        log("fitting: row struct %s not found; rows without BodyMask add nothing" % path)
        return {}
    return plain(found)


def _defaults(src, tpkg, row_struct, defaults_of):
    """The row struct defaults of a table (read once per struct path into defaults_of)."""
    struct_path = (sources.ref_paths(tpkg, row_struct) or [None])[0] if tpkg is not None and row_struct else None
    if struct_path not in defaults_of:
        defaults_of[struct_path] = _struct_defaults(src, struct_path or CLOTHES_STRUCT)
    return defaults_of[struct_path]


class _Parsed:
    def __init__(self, materials, slot_names=None):
        self.materials = materials
        self.slot_names = slot_names or []


def _parse(src, mesh):
    """Without a cache: the material package of each slot of a mesh read from its package (error text; None: no package)."""
    try:
        got = src.package(mesh)
        m = skelmesh.read(got[0], got[1]) if got else None
    except (PakError, skelmesh.MeshError) as e:
        return str(e)
    return _Parsed(sources.material_paths(m), m.slot_names) if m else None


def _slot_materials(own, slot_names, overrides, exists):
    """The material of each slot after Clothes_Comp.Wear: SetMaterial(i, the mesh's own) for every slot, then each entry
    of the row's Materials in order, SetMaterial(0, m) for the slot name None, else SetMaterialByName (the first slot of
    that name, no case; a name the mesh does not have changes nothing). A null material (not resolved or not there)
    leaves the mesh's own: GetMaterial falls back to it when the override is null (engine)."""
    out = list(own)
    for slot_name, path in overrides:
        if str(slot_name).lower() == "none":
            i = 0 if out else None
        else:
            i = next((n for n, sn in enumerate(slot_names) if str(sn).lower() == str(slot_name).lower()), None)
        if i is not None and i < len(out):
            out[i] = path if path and exists(path) else own[i]
    return out


def _piece(table, name, raw, tpkg, src, groups, found_meshes, meshes, origin, defaults=None, memo=None):
    """One row of a clothes table as a piece (see list_items); found_meshes caches what a mesh path gave for the run,
    memo the material packages read for the colour slots."""
    from tkaread.fitting import colors
    row = plain(raw)
    problems = []

    def resolve(ref):
        if tpkg is None:
            return None
        found = sources.ref_paths(tpkg, ref)
        if len(found) > 1 and "ambiguous_ref" not in problems:   # only without the index (name lookup)
            problems.append("ambiguous_ref")
        return found[0] if found else None
    mesh = resolve(row.get("Mesh"))
    icon = resolve(row.get("Icon"))
    overrides = []
    for m in row.get("Materials") or []:
        e = plain(m) if isinstance(m, dict) else {}
        overrides.append((_text(e.get("SlotName")) or "None", resolve(e.get("Material"))))
    materials, own, slot_names = [], [], []
    if mesh and mesh not in found_meshes:
        found_meshes[mesh] = meshes.get(mesh) if meshes else _parse(src, mesh)
    m = found_meshes.get(mesh) if mesh else None
    if m is None:
        problems.append("mesh_missing")
    elif isinstance(m, str):
        problems.append("mesh_unreadable:" + m)
    else:
        own = list(m.materials)
        slot_names = list(getattr(m, "slot_names", None) or [])
        for i, path in enumerate(_slot_materials(own, slot_names, overrides, src.exists)):
            if path and src.exists(path):
                materials.append(path)
            else:
                materials.append(None)
                problems.append("material_missing:%d" % i)
    adjustable = bool(row.get("ColorAdjustable"))
    color_slots, default_color = [], None
    if adjustable:                                        # no mesh: no slot, Default Color from colors.fill_no_color
        bad = []
        color_slots, default_color = colors.piece(src, [p if p and src.exists(p) else None for p in own], materials,
                                                  slot_names, memo if memo is not None else {}, bad)
        if bad:                                           # a material whose properties were misread (formats.props)
            problems.append("props_misread")
    slot = _text(row.get("TypeName")) or ""
    return {"id": "%s:%s" % (table, name), "row": str(name), "table": table, "origin": origin, "slot": slot,
            "group": groups.get(slot.lower(), ""),
            "shop_group": _text(row.get("Group")) or "", "mesh": mesh, "materials": materials, "icon": icon,
            "color_adjustable": adjustable, "color_slots": color_slots, "default_color": default_color,
            "body_mask": row.get("BodyMask", (defaults or {}).get("BodyMask")),
            "heel": [_number(row.get(k)) for k in ("HeelHeight", "Thickness", "MorphWeight")],
            "hat": _hat_name(row, defaults),
            # Camera_Appearance.On Player Wear Clothes: the view the game turns to when the piece goes on
            "camera_focus": int(_number(row.get("CameraFocus", (defaults or {}).get("CameraFocus")))),
            "problems": problems}


def _hat_name(row, defaults):
    """Clothes_Comp.Wear 506-681: flag = |CameraFocus| when CameraFocus < 0 (else 0); flag 1: hat name =
    DressupAnimation (the HatsTable row Update Hair with this Hat looks up). None for any other piece."""
    d = defaults or {}
    focus = _number(row.get("CameraFocus", d.get("CameraFocus")))
    if focus is None or focus >= 0 or abs(int(focus)) != 1:
        return None
    name = _text(row.get("DressupAnimation", d.get("DressupAnimation")))
    return name if name and name != "None" else None


def list_items(facts, src, types=None, meshes=None):
    """The pieces of every clothes table. types: the slot rules (wardrobe.types_from_table); a piece's group is its slot's
    group there, the row's own Group field is kept as shop_group. meshes: an object with get(asset) that
    serves a mesh's material packages from a cache; without it every mesh is parsed here."""
    out = []
    groups = {str(k).lower(): (t or {}).get("Group") or "" for k, t in (types or {}).items()}   # FNames compare without case
    found_meshes = {}                                     # path -> object with .materials, error text, or None (package missing)
    defaults_of = {}                                      # row struct path -> its defaults (plain names)
    memo = {}                                             # material packages read for the colour slots
    for table in clothes_tables(facts):
        rows = (facts["tables"][table] or {}).get("rows") or {}
        tpkg, indexed, row_struct = _table(table, src)
        if indexed is not None:
            rows = indexed                                # same rows, references with their import index
        defaults = _defaults(src, tpkg, row_struct, defaults_of)
        for name, raw in rows.items():
            out.append(_misread(_piece(table, name, raw, tpkg, src, groups, found_meshes, meshes, "mod", defaults, memo),
                                rows, name))
    return out


def _misread(it, rows, name):
    """A row in which the guarded reader refused a runaway count (tablerows.Rows.misread): problem props_misread."""
    if name in getattr(rows, "misread", ()) and "props_misread" not in it["problems"]:
        it["problems"].append("props_misread")
    return it


def parent_tables(src):
    """The ParentTables of the game's com_ClothesTable in their order (later ones win for equal row names)."""
    try:
        got = src.package(COMPOSITE)
    except PakError:
        return []
    if not got:
        return []
    try:
        pkg = Package.from_bytes(got[0], got[1])
        ent = next((e for e in dump_bytes(got[0], got[1]).values() if e.get("class") == "CompositeDataTable"), None)
    except READ_ERRORS:
        return []
    out = []
    for ref in ((ent or {}).get("props") or {}).get("ParentTables") or []:
        p = sources.ref_path(pkg, ref)
        if p and p not in out:
            out.append(p)
    return out


def list_game_items(src, types=None, meshes=None, shadow=None):
    """The pieces of the game's clothes tables (com_ClothesTable's ParentTables, in that order), as list_items gives them
    with "origin": "game". shadow: the row names of the mod; the mod's table is added to com_ClothesTable after the
    game's (a later table wins for an equal row name), so a game row of such a name is covered: "shadowed_by": "mod" and
    the problem shadowed."""
    groups = {str(k).lower(): (t or {}).get("Group") or "" for k, t in (types or {}).items()}
    shadow = {str(s).lower() for s in shadow or ()}                # FNames compare without case
    found, defaults_of, out, memo = {}, {}, [], {}
    for table in parent_tables(src):
        tpkg, rows, row_struct = _table(table, src)
        defaults = _defaults(src, tpkg, row_struct, defaults_of) if rows else {}
        for name, raw in (rows or {}).items():
            it = _misread(_piece(table, name, raw, tpkg, src, groups, found, meshes, "game", defaults, memo), rows, name)
            if str(name).lower() in shadow:
                it["shadowed_by"] = "mod"
                it["problems"].append("shadowed")
            out.append(it)
    return out


def game_rows(src):
    """[{"id", "row"}] of the game's clothes tables (com_ClothesTable's ParentTables in order) without reading meshes:
    enough to find a row by name as GetDataTableRowFromName does (by_row)."""
    out = []
    for table in parent_tables(src):
        _tpkg, rows, _rs = _table(table, src)
        out += [{"id": "%s:%s" % (table, name), "row": str(name)} for name in rows or {}]
    return out


def game_rules(src):
    """Allow Naked and Default Clothes of TKA_GameState_Base's class default object (Is Nude Allowed, Check Appearence).
    A value the CDO does not write is the variable's default (false, empty). Without the package (no game) nudity is
    allowed: there are no default rows of the underwear rule then either, it would have nothing to put on."""
    none = {"allow_naked": True, "default_clothes": []}
    try:
        got = src.package(GAME_STATE)
    except PakError:
        return none
    if not got:
        return none
    props = None
    try:
        for name, e in dump_bytes(got[0], got[1]).items():
            if name.startswith("Default__"):
                props = e.get("props") or {}
    except READ_ERRORS:
        return none
    if props is None:
        return none
    return {"allow_naked": bool(props.get("Allow Naked", False)),
            "default_clothes": [str(x) for x in props.get("Default Clothes") or []]}


def by_row(pieces):
    """{row name in lower case: piece} as GetDataTableRowFromName(com_ClothesTable) finds a row: the game's tables in
    their order, then the mod's (pieces in that order); the last of an equal name wins."""
    out = {}
    for it in pieces:
        out[str(it["row"]).lower()] = it
    return out
