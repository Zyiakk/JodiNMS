"""Jodi's hair as Jodi_Base and Hair_Comp make it.

Load Player Makeup -> Change Hairstyle Ex(Makeup Hairstyle Name) (Character_Player_Base): GetDataTableRowFromName(
HairstyleTable, name); a row: Remove Hair, then per mesh of the row a Hair_Comp with Init(mesh, Mesh, Roughness, Get
Hairstyle Color()); no row (unknown, or None in a fresh save): Change Hairstyle(GetDataTableRowNames()[0]), which Jodi_Base
overrides: Makeup Hairstyle Name = that row, Makeup Hair Color = TKA Game Instance.Get Hair Color(row) (TKAHairstyles.sav's
Hair Colors, else the colour literal of its graph, read from the install: fitting.gamevalues "hair_color"), then the parent's Change Hairstyle -> Change Hairstyle Ex(row).
Jodi_Base's Get Hairstyle Color is Makeup Hair Color. Hair_Comp.Init: SetSkeletalMesh, attach to the body,
SetMasterPoseComponent(body) - posed as the clothes are -, and for each slot whose GetBaseMaterial() is M_Hair_Master a MID
with Roughness = the row's; then Change Color: TipColor = the colour on those MIDs.

The table is the game's with the rows of every installed mod merged by Load DLC (Hairstyle -> Mod_HairstyleTable, as
makeup._Tables does for SkinTable and EyeTable): the game's rows and their packages from the startup paks, a mod's from
every mounted pak."""
import struct
import tkaread.converters  # noqa: F401
from tkaread.fitting import makeup, material, sources
from tkaread.formats.pak import PakError

TABLE = "/Game/Project/Hairstyle/HairstyleTable"
MOD_TABLE = "Mod_HairstyleTable"
KIND = "Hairstyle"                                    # the Tables entry of a mod's TKA_Mod_Table
MASTER = "M_Hair_Master"
MASTER_PATH = "/Game/Ariana_P2/Materials/Bodies/Hairs/M_Hair_Master"   # Hair_Comp.Init: obj:M_Hair_Master.M_Hair_Master
HATS_TABLE = "/Game/Project/Clothes/HatsTable"         # Load DLC: Hats -> HatsTable / "Mod_HatTable"
WET = "wet"                                            # Update hair for hat leaves the wet hair as it is
_MATERIAL_CLASSES = ("Material", "MaterialInstanceConstant")


def _row(pkg, r):
    meshes = [p for ref in (r.get("meshes") or []) for p in sources.ref_paths(pkg, ref)[:1]]
    return {"meshes": meshes, "roughness": float(r.get("Roughness") or 0.0)}


def rows(src, path=TABLE):
    """{row name: {"meshes": [SkeletalMesh package paths], "roughness": Roughness}} of one hairstyle table read through
    src (anything with package(path)), in the table's order; a field a row does not write has the row struct's default
    (UUserDefinedStruct::InitializeStruct). {} without the table."""
    pkg, raw, spath = makeup._table_rows(src, path)
    if pkg is None:
        return {}
    defaults = makeup._struct_defaults(src, spath)
    from tkaread.fitting import plain
    return {str(name): _row(pkg, dict(defaults, **plain(props))) for name, props in raw}


def table(game):
    """The HairstyleTable as Load DLC leaves it (game: mounts.Game): {row name: {"meshes", "roughness", "early"}}, the
    game's rows first (early: loaded with the table at startup), then each mod row of a new name."""
    return _table(makeup._Tables(game))


def _table(t):
    return {name: dict(_row(pkg, r), early=early) for pkg, r, name, early in t.rows(TABLE).values()}


def choose(table, name):
    """The row Change Hairstyle Ex ends with: the row of that name (FName: without case), else the first; None when the
    table has no rows."""
    if name:
        low = str(name).lower()
        for n in table:
            if n.lower() == low:
                return n
    return next(iter(table), None)


def _default(default):
    from tkaread.fitting import gamevalues
    return list(default) if default is not None else list(gamevalues.NEUTRAL["hair_color"])


def saved_color(hair_colors, name, default=None):
    """TKA Game Instance.Get Hair Color(name): TKAHairstyles.sav's colour of that name (Map_Find on FName keys), else
    default (the graph's own colour, fitting.gamevalues "hair_color"; None: the neutral one)."""
    low = str(name or "").lower()
    found = next((v for k, v in (hair_colors or {}).items() if str(k).lower() == low), None)
    return list(found) if found else _default(default)


def color(appearance, hair_colors, chosen, mirror=False, default=None):
    """The hair colour the game gives the row chosen: the save's own row as loaded (Load Player Makeup found it) has the
    save's Hair Color; any other - the first row for an unknown or no name, or any row chosen in the mirror (mirror=True,
    Jodi_Base's Change Hairstyle, even the save's own row) - Get Hair Color(row) (saved_color with default)."""
    app = appearance or {}
    saved = app.get("hairstyle")
    if not mirror and chosen and saved and str(chosen).lower() == str(saved).lower():
        return list(app.get("hair_color") or _default(default))
    return saved_color(hair_colors, chosen, default)


def master_override(roughness, tip):
    """What Hair_Comp sets on the MID of a slot whose base material is M_Hair_Master: Roughness (Init) and TipColor
    (Change Color)."""
    return {"scalars": {"Roughness": float(roughness)}, "vectors": {"TipColor": [float(c) for c in tip]}}


def _hat(pkg, r):
    c = r.get("hatcenterinbodyspace") or {}
    return {"center": [float(c.get(k, 0.0)) for k in "xyz"], "front": float(r.get("frontheightoffset") or 0.0),
            "back": float(r.get("backheightoffset") or 0.0), "half": float(r.get("halfblendheight") or 0.0),
            "incompatible": [p for ref in (r.get("incompatiblehairparts") or []) for p in sources.ref_paths(pkg, ref)[:1]],
            "defaults": [str(n) for n in (r.get("defaulthairstyles") or []) if n is not None]}


def hats(game):
    """The HatsTable as Load DLC leaves it (the game's rows, then the mods' Mod_HatTable rows of new names):
    {row name in lower case: {"center", "front", "back", "half", "incompatible": [mesh paths], "defaults": [names]}}."""
    return _hats(makeup._Tables(game))


def _hats(t):
    return {low: _hat(pkg, r) for low, (pkg, r, _name, _early) in t.rows(HATS_TABLE).items()}


class HairState:
    """Jodi's Hair Comps as Character_Player_Base and Clothes_Comp keep them over the clothes put on and taken off:
    Change Hairstyle Ex (new comps for a row: visible, without vertex colours), Update hair for hat after every change of
    the clothes (update body mask) and every hairstyle change, Update Hair with this Hat per worn piece with a hat name.
    table: {row: {"meshes": [...]}} (table order), hats: hats(), app: the look (makeup.complete), hair_colors:
    TKAHairstyles.sav's; pick: a row chosen in the mirror (Jodi_Base's Change Hairstyle) instead of the save's;
    default: Get Hair Color's own colour (fitting.gamevalues "hair_color"; None: the neutral one)."""

    def __init__(self, table, hat_rows, app, hair_colors, pick=None, default=None):
        self.table, self.hats, self.hair_colors = dict(table), dict(hat_rows or {}), dict(hair_colors or {})
        self.default = _default(default)
        self.current, self.parts = None, []
        app = app or {}
        if pick:                                   # Jodi_Base.Change Hairstyle: Makeup name and colour first
            self.saved, self.color = str(pick), saved_color(hair_colors, pick, self.default)
        else:                                      # Load Player Makeup -> Change Hairstyle Ex(Makeup Hairstyle Name)
            self.saved, self.color = app.get("hairstyle"), list(app.get("hair_color") or self.default)
        self._worn = []
        self.change_ex(self.saved, update=bool(pick))

    def _row(self, name):
        low = str(name or "").lower()
        return next((n for n in self.table if n.lower() == low), None) if name else None

    def change_ex(self, name, update=False):
        """Change Hairstyle Ex(name); a name the table has not: Jodi_Base's Change Hairstyle(first row) - Makeup name
        and colour (Get Hair Color) - then the parent's: Change Hairstyle Ex(first row), Update hair for hat."""
        row = self._row(name)
        if row is None:
            first = next(iter(self.table), None)
            if first is None:
                self.current, self.parts = None, []
                return
            self.saved, self.color = first, saved_color(self.hair_colors, first, self.default)
            self.change_ex(first)
            self.update(self._worn)
            return
        self.current = row                         # Remove Hair, a Hair_Comp per mesh (Init: visible, no colours)
        self.parts = [{"mesh": m, "visible": True, "hat": None} for m in self.table[row].get("meshes") or []]
        if update:
            self.update(self._worn)

    def update(self, worn_hats):
        """Update hair for hat with the worn pieces' hat names in the order put on (None: a piece without one)."""
        self._worn = list(worn_hats)
        if self.current is None:
            return
        cur, saved = self.current.lower(), str(self.saved or "").lower()
        if saved != cur and cur != WET:            # 26-200: back to Get Hairstyle Name()
            self.change_ex(self.saved)
        valid = False
        for name in self._worn:                    # Clothes_Comp.Update Hair with this Hat
            if not name or str(name).lower() == "none":
                continue
            hat = self.hats.get(str(name).lower())
            if hat is None:
                continue
            valid = True
            defaults = hat["defaults"]
            if defaults and self.current.lower() not in [d.lower() for d in defaults]:
                self.change_ex(defaults[0])        # 1157-1221
            bad = {p.lower() for p in hat["incompatible"]}
            for part in self.parts:                # 385-1136: hide, then ModifyHairMeshVertexColor on every comp
                if part["mesh"].lower() in bad:
                    part["visible"] = False
                part["hat"] = hat
        if not valid:                              # 609-969: Reset Hair on every comp
            for part in self.parts:
                part["visible"], part["hat"] = True, None

    def view(self):
        """The hair as it is now: {"row", "color", "hidden": ["hair:<i>"] (the parts a hat hides), "hats": {"hair:<i>":
        hat} (the hat on each part)}."""
        return {"row": self.current, "color": list(self.color),
                "hidden": ["hair:%d" % i for i, p in enumerate(self.parts) if not p["visible"]],
                "hats": {"hair:%d" % i: dict(p["hat"]) for i, p in enumerate(self.parts) if p["hat"] is not None}}


class _Source:
    """Packages read as the game loads them for a row: from the startup paks for a game row (and for what the game's rows
    load with the table), else from every mounted pak (makeup._Tables.resolve, which also notes the pak of each)."""

    def __init__(self, t, early):
        self.t, self.early = t, early

    def _chain(self, asset):
        g = self.t.game
        return g.startup if self.early or asset.lower() in self.t.early else g.full

    def package(self, asset):
        if not isinstance(asset, str) or self.t.resolve(asset, self.early) is None:
            return None
        return self._chain(asset).package(asset)


def _materials(got):
    """The material packages a mesh package imports (its slots' materials)."""
    from uasset_pkg import Package
    try:
        pkg = Package.from_bytes(got[0], got[1])
    except (ValueError, IndexError, KeyError, NotImplementedError, struct.error, UnicodeDecodeError):
        return []
    out = []
    for k, im in enumerate(pkg.imports):
        if im.class_name in _MATERIAL_CLASSES:
            p = sources.import_path(pkg, -(k + 1))
            if p and p not in out:
                out.append(p)
    return out


def resolve(game, app, hair_colors, hairstyle=None, show=None, default=None):
    """The hair of a look with the game's tables after Load DLC (game: mounts.Game): {"hairstyles": [row names],
    "rows": {row: [meshes]}, "hats": hats(), "hair": {"name", "meshes", "roughness", "color"} or None, "paks": {package:
    [local pak of its .uasset, .uexp, .ubulk]} of every package the hair's meshes, materials and textures are read from,
    "problems": [code]}. hairstyle: a row chosen in the mirror (Jodi_Base's Change Hairstyle) instead of the save's;
    show: the row the Hair Comps have now (a hat's default hairstyle, HairState.current; default: the saved one);
    default: Get Hair Color's own colour (HairState)."""
    t = makeup._Tables(game)
    rows_ = _table(t)
    if not rows_:
        return {"hairstyles": [], "rows": {}, "hats": {}, "hair": None, "paks": {},
                "problems": ["hair_table_missing"] + t.problems}
    hat_rows = _hats(t)
    state = HairState(rows_, hat_rows, app, hair_colors, hairstyle, default)
    name = choose(rows_, show) if show else state.current
    row = rows_[name]
    src = _Source(t, row["early"])
    memo = {}
    for mesh in row["meshes"]:
        try:
            got = src.package(mesh)
        except PakError:
            got = None
        for mat in _materials(got) if got else ():
            names = []
            try:
                _chain, tex = material.material_chain(mat, src, memo, names)
            except PakError:
                continue
            for p in tex.values():
                t.resolve(p, row["early"])
    hair = {"name": name, "meshes": list(row["meshes"]), "roughness": row["roughness"], "color": list(state.color)}
    return {"hairstyles": list(rows_), "rows": {n: list(r["meshes"]) for n, r in rows_.items()}, "hats": hat_rows,
            "hair": hair, "paks": dict(t.paks), "problems": list(t.problems)}
