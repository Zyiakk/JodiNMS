"""Which pak the game reads a package from, and which mod rows its loader merges into its tables, as UE 4.27 and the
game do it. Only reads: the game folder is listed and its paks'
indexes and a few packages are read.

- Startup (FPakPlatformFile::Initialize -> MountAllPakFiles): every *.pak below Content/Paks/, ~mods/ included, is
  found, the list is sorted in descending order (FString >, FGenericPlatformStricmp) and mounted in that order.
- The Intro map calls TKA_GameInstance's Load DLC: MountPaksFromPaths([ProjectModsDir(), ProjectDir() + "DLC/", the
  workshop items' folders]) -> MountAllPakFiles over all of them at once, sorted the same way.
- Mount gives each pak the order GetPakOrderFromPakFilePath (3 below Content/, 0 for Mods/) plus 100 * its chunk version
  when the name ends in _P.pak, adds it to the pak list and stable-sorts the list by order, highest first.
- A file is read from the first pak in the list that has it (FindFileInPakFiles), each file (.uasset, .uexp, .ubulk) on
  its own.
- MergeDLCTable(DLC_MainTable) walks the mounted paks in list order: a pak whose /Game/Mod/<pak name>/TKA_Mod_Table has a
  row adds that first row as row <pak name>; a name starting with TKA_DLC_ is the game's own DLC (/Game/DLC/<pak
  name>/TKA_DLC_Table, its first row name the app id SteamActor must hold).
  Load DLC then calls MergeDLCTables(game table, pak name, Mod_<…>Table, is dlc) per entry of the row's Tables: every row
  of /Game/Mod/<pak name>/Mod_<…>Table the game's table does not have yet is added; an existing row stays."""
import copy, functools, os, re, threading
from collections import namedtuple
import tkaread.converters  # noqa: F401
from pakio import norm_key
from tkaread.formats import pak as pakfmt

PROJECT_NAME = "TheKillingAntidote"
PROJECT = "../../../%s/" % PROJECT_NAME        # FPaths::ProjectDir() of the packaged game, relative to Binaries/Win64
CONTENT = PROJECT + "Content/"                 # ProjectContentDir()
ENGINE_CONTENT = "../../../Engine/Content/"
SAVED = PROJECT + "Saved/"
PAKS = CONTENT + "Paks/"                       # GetPakFolders: ProjectContentDir() + "Paks/"
MODS = PROJECT + "Mods/"                       # FPaths::ProjectModsDir() = ProjectDir() + "Mods/"
DLC_DIR = PROJECT + "DLC/"                     # Load DLC: ProjectDir() + "DLC/"
GAME_CONTENT = PROJECT_NAME + "/Content/"
DLC_PREFIX = "TKA_DLC_"

Mount = namedtuple("Mount", "engine order path")   # the pak's file name as the engine has it, its order, the local file


def _lower(c):
    return c + 32 if 65 <= c <= 90 else c


def _units(s):
    b = s.encode("utf-16-le", "surrogatepass")
    return [b[i] | b[i + 1] << 8 for i in range(0, len(b), 2)]


def stricmp(a, b):
    """FGenericPlatformStricmp (TCHAR = UTF-16 on Windows): ASCII in lower case, any other unit as it is; < 0, 0, > 0."""
    ua, ub = _units(a) + [0], _units(b) + [0]
    for c1, c2 in zip(ua, ub):
        if c1 == c2:
            if c1 == 0:
                return 0
            continue
        if (c1 | c2) & 0xFFFFFF80 == 0:
            d = _lower(c1) - _lower(c2)
            if d:
                return d
        else:
            return c1 - c2
    return 0


def sort_descending(names):
    """FoundPakFiles.Sort(TGreater<FString>()): FString > compares with Stricmp."""
    return sorted(names, key=functools.cmp_to_key(stricmp), reverse=True)


def _istarts(s, prefix):
    return len(s) >= len(prefix) and stricmp(s[:len(prefix)], prefix) == 0


_ATOI = re.compile(r"\s*([+-]?\d+)")


def _is_numeric(s):
    """FString::IsNumeric: not empty; FCString::IsNumeric: an optional sign, then digits and at most one dot."""
    if not s:
        return False
    t = s[1:] if s[0] in "+-" else s
    return t.count(".") <= 1 and all(c == "." or "0" <= c <= "9" for c in t)


def _atoi(s):
    m = _ATOI.match(s)
    return int(m.group(1)) if m else 0


def _find_back(s, sub, start):
    """FString::Find(sub, CaseSensitive, FromEnd, start): the last match beginning at start - len(sub) or before."""
    if start < 0 or start >= len(s):
        start = len(s)
    for i in range(start - len(sub), -1, -1):
        if s.startswith(sub, i):
            return i
    return -1


def pak_order(engine):
    """The read order Mount gives a pak: GetPakOrderFromPakFilePath, plus 100 * chunk version for <...>_P.pak (version
    1, or n + 1 for <...>_<n>_P.pak with n >= 1). uint32 as the engine keeps it."""
    if _istarts(engine, "%sPaks/%s-" % (CONTENT, PROJECT_NAME)):
        order = 4
    elif _istarts(engine, CONTENT):
        order = 3
    elif _istarts(engine, ENGINE_CONTENT):
        order = 2
    elif _istarts(engine, SAVED):
        order = 1
    else:
        order = 0
    if len(engine) >= 6 and stricmp(engine[-6:], "_P.pak") == 0:
        version = 1
        end = _find_back(engine, "_", -1)
        if end > 0:
            start = _find_back(engine, "_", end - 1)
            if start != -1:
                text = engine[start + 1:end]
                if _is_numeric(text) and _atoi(text) >= 1:
                    version = (_atoi(text) + 1) & 0xFFFFFFFF
        order = (order + 100 * version) & 0xFFFFFFFF
    return order


def _found(local_dir, engine_dir):
    """FindPakFilesInDirectory: every file below the folder matching *.pak (any case), as (engine name, local path)."""
    out = []
    if not local_dir or not os.path.isdir(local_dir):
        return out
    for d, dirs, files in os.walk(local_dir):
        for f in files:
            if f.lower().endswith(".pak"):
                rel = os.path.relpath(os.path.join(d, f), local_dir).replace(os.sep, "/")
                out.append((engine_dir + rel, os.path.join(d, f)))
    return out


def _mount_all(mounted, found):
    """MountAllPakFiles: sorted in descending order; a pak of a name already mounted is skipped (TSet<FString>)."""
    have = {m.engine.lower() for m in mounted}
    local = dict(found)
    out = []
    for engine in sort_descending([e for e, _p in found]):
        if engine.lower() in have:
            continue
        have.add(engine.lower())
        out.append(Mount(engine, pak_order(engine), local[engine]))
    return out


def pak_list(seq):
    """The pak list after mounting seq in that order: stable-sorted by order, highest first (FPakListEntry <)."""
    return sorted(seq, key=lambda m: -m.order)


def _same(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _item_folders(game):
    root = game.workshop
    if not root or not os.path.isdir(root):
        return []
    return [i for i in sorted(os.listdir(root)) if os.path.isdir(os.path.join(root, i))]


def workshop_items(game, roots=None):
    """(the workshop items Load DLC mounts, problem code or None). SteamActor.LoadWorkshopItems takes
    ISteamUGC::GetSubscribedItems (STEAMUGC_INTERFACE_VERSION015, the current user's subscriptions) and of those the ones
    GetItemState reports installed (bit 4). Steam keeps both on disk: in Steam's userdata folder, per account:
    ugc/<app>_subscriptions.vdf (subscribedfiles: publishedfileid, disabled_locally) and
    <library>/steamapps/workshop/appworkshop_<app>.acf
    (WorkshopItemsInstalled). Read only; an item disabled locally is left out. When the files cannot be read and an item
    folder holds paks, no item is mounted and appearance_workshop_unknown says so."""
    from tkaread import gamedir
    folders = [i for i in _item_folders(game) if _found(os.path.join(game.workshop, i), "")]
    if not folders:
        return set(), None
    acf = gamedir.read_vdf(os.path.join(game.library, "steamapps", "workshop",
                                        "appworkshop_%s.acf" % gamedir.APP_ID)) if game.library else None
    client = gamedir.steam_client(game.library, roots)
    account = gamedir.steam_account(client) if client else None
    subs = gamedir.read_vdf(os.path.join(client, "userdata", str(account), "ugc", "%s_subscriptions.vdf" % gamedir.APP_ID)) \
        if account else None
    installed = ((acf or {}).get("AppWorkshop") or {}).get("WorkshopItemsInstalled")
    listed = (subs or {}).get("subscribedfiles")
    if not isinstance(installed, dict) or not isinstance(listed, dict):
        return None, "appearance_workshop_unknown"
    subscribed = {str(e.get("publishedfileid")) for e in listed.values()
                  if isinstance(e, dict) and str(e.get("disabled_locally", "0")) != "1"}
    return subscribed & set(installed), None


def installed_dlc(game):
    """The DLC app ids BIsDlcInstalled would report: the app manifest's InstalledDepots entries with a dlcappid (Steam
    installs a DLC's depot only when it is owned); None when the manifest cannot be read."""
    from tkaread import gamedir
    st = (gamedir.read_vdf(game.appmanifest) or {}).get("AppState") if game and game.appmanifest else None
    if not isinstance(st, dict):
        return None
    out = set()
    for d in (st.get("InstalledDepots") or {}).values():
        if isinstance(d, dict) and str(d.get("dlcappid") or "").isdigit():
            out.add(int(d["dlcappid"]))
    return out


def _workshop(game, items):
    """The paks of the given workshop items as Load DLC adds them: each item's install folder
    (<library>/steamapps/workshop/content/<app id>/<item id>, as GetItemInstallInfo gives it), searched recursively.
    Engine names are the absolute folder plus "/" and the file: they begin with a drive letter (or "/"), so they sort
    above "../../../" and get order 0."""
    out = []
    for item in _item_folders(game):
        if item in (items or ()):
            d = os.path.join(game.workshop, item)
            out += _found(d, os.path.abspath(d).replace("\\", "/") + "/")
    return out


def installed(game, shown=None, workshop=None):
    """(startup mounts, Load DLC mounts) in the order they are mounted: Content/Paks/ (the game's paks and ~mods/), then
    in one MountAllPakFiles call Mods/, DLC/ and the workshop items given (workshop_items). shown: a mod pak as an install
    would put it, {"folder": "Mods" | "~mods", "name": file name in the game, "path": the pak file, "drop": [game files it
    replaces]}; when a file in the game is that file (os.path.samefile, e.g. a hard link), it is in the game already and
    counts once, as it is."""
    if not game or not game.paks:
        return [], []
    start = _found(game.paks, PAKS)
    dlc = _found(game.mods, MODS)
    if game.inner:
        dlc += _found(os.path.join(game.inner, "DLC"), DLC_DIR)
    dlc += _workshop(game, workshop)
    if shown and not any(_same(p, shown["path"]) for _e, p in start + dlc):
        drop = [os.path.normcase(os.path.abspath(p)) for p in shown.get("drop") or ()]
        start = [(e, p) for e, p in start if os.path.normcase(os.path.abspath(p)) not in drop]
        dlc = [(e, p) for e, p in dlc if os.path.normcase(os.path.abspath(p)) not in drop]
        if shown["folder"] == "~mods":
            engine = PAKS + "~mods/" + shown["name"]
            start = [(e, p) for e, p in start if e.lower() != engine.lower()] + [(engine, shown["path"])]
        else:
            engine = MODS + shown["name"]
            dlc = [(e, p) for e, p in dlc if e.lower() != engine.lower()] + [(engine, shown["path"])]
    first = _mount_all([], start)
    return first, _mount_all(first, dlc)


def state(seq):
    """What the result of reading through these mounts depends on: every pak's name, order, file, size and mtime."""
    out = []
    for m in seq:
        try:
            st = os.stat(m.path)
            out.append((m.engine, m.order, m.path, st.st_size, st.st_mtime_ns))
        except OSError:
            out.append((m.engine, m.order, m.path, None, None))
    return tuple(out)


# --- reading

_PAKS = {}                       # (local path, size, mtime) -> (parsed pak, its file closed; {path in lower case: key}) or error
_PAKS_KEEP = 4096
_PAKS_LOCK = threading.Lock()


def _open(path, key_from):
    """The converters' pak reader of a local pak (an encrypted one with the installed game's key)."""
    try:
        return pakfmt._open(path)
    except pakfmt.PakError as e:
        key = pakfmt.game_key(key_from) if key_from and "encrypted" in str(e) else None
        if not key:
            raise
        return pakfmt._open(path, key)


def _close(pk):
    f = getattr(pk, "f", None)
    if f is not None:
        f.close()


def _parsed(path, key_from):
    """(parsed pak with its file closed, {path below the game root in lower case: key}); parsed once per file state
    (a game pak's index is AES-decrypted, which takes seconds); a PakError when it cannot be read."""
    try:
        st = os.stat(path)
        k = (path, st.st_size, st.st_mtime_ns)
    except OSError as e:
        raise pakfmt.PakError(str(e)) from None
    with _PAKS_LOCK:
        got = _PAKS.get(k)
    if got is None:
        try:
            pk = _open(path, key_from)
            try:
                got = (pk, {norm_key(pk.mount, f).lower(): f for f in pk.files})
            finally:
                _close(pk)
        except pakfmt.PakError as e:
            got = str(e)
        with _PAKS_LOCK:
            for old in [o for o in _PAKS if o[0] == path and o != k]:
                del _PAKS[old]                    # the pak changed: its old index goes
            while len(_PAKS) >= _PAKS_KEEP:
                _PAKS.pop(next(iter(_PAKS)))
            _PAKS[k] = got
    if isinstance(got, str):
        raise pakfmt.PakError(got)
    return got


def _index(path, key_from):
    return _parsed(path, key_from)[1]


def _file(asset, ext):
    return GAME_CONTENT + asset[len("/Game/"):] + ext if isinstance(asset, str) and asset[:6].lower() == "/game/" else None


class _Reader:
    """Reads files out of local paks for one computation: each pak's parsed index is shared, its file opened once
    here and closed with close() (a pak left open could not be replaced or removed on Windows)."""

    def __init__(self, key_from):
        self.key_from, self.unreadable, self._open = key_from, set(), {}

    def index(self, path):
        try:
            return _index(path, self.key_from)
        except pakfmt.PakError:
            self.unreadable.add(path)
            return None

    def read(self, path, key):
        pk = self._open.get(path)
        if pk is None:
            pk = copy.copy(_parsed(path, self.key_from)[0])
            pk.f = open(path, "rb")
            self._open[path] = pk
        try:
            return pk.read(key)
        except SystemExit as e:
            raise pakfmt.PakError(str(e)) from None

    def close(self):
        for pk in self._open.values():
            _close(pk)
        self._open = {}


class Chain:
    """The pak list of one moment: a file is read from the first pak that has it."""

    def __init__(self, paks, reader):
        self.paks, self.reader = list(paks), reader
        self._map = None

    def _lookup(self):
        if self._map is None:
            self._map = {}
            for m in self.paks:
                idx = self.reader.index(m.path)
                for low, key in (idx or {}).items():
                    self._map.setdefault(low, (m, key))
        return self._map

    def file_pak(self, rel):
        """(Mount, key) of the pak a file (path below the game root) is read from, or None."""
        return self._lookup().get(rel.lower()) if rel else None

    def files(self, asset):
        """The local pak of the package's .uasset, .uexp and .ubulk (None for one that is nowhere)."""
        out = []
        for ext in (".uasset", ".uexp", ".ubulk"):
            got = self.file_pak(_file(asset, ext))
            out.append(got[0].path if got else None)
        return out

    def where(self, asset):
        """The local pak the package's .uasset is read from, or None when the package is nowhere."""
        got = self.file_pak(_file(asset, ".uasset"))
        return got[0].path if got else None

    def exists(self, asset):
        return self.where(asset) is not None

    def package(self, asset):
        """(uasset, uexp, ubulk or None, local pak of the uasset) of a package, or None when its .uasset is nowhere."""
        ua = self.file_pak(_file(asset, ".uasset"))
        if ua is None:
            return None
        ue = self.file_pak(_file(asset, ".uexp"))
        ub = self.file_pak(_file(asset, ".ubulk"))
        rd = self.reader.read
        return rd(ua[0].path, ua[1]), rd(ue[0].path, ue[1]) if ue else b"", rd(ub[0].path, ub[1]) if ub else None, ua[0].path


class Game:
    """The game's packages as they are when Load DLC has run: startup (Content/Paks/, mounted before the GameInstance
    and the Intro map load) and full (Mods/ too)."""

    def __init__(self, startup, dlc, key_from, dlc_installed=None):
        self.dlc_installed = dlc_installed           # app ids (installed_dlc); None: unknown
        self.problems = []
        self.reader = _Reader(key_from)
        self.unreadable = self.reader.unreadable
        self.startup = Chain(pak_list(startup), self.reader)
        self.full = Chain(pak_list(list(startup) + list(dlc)), self.reader)
        self._main = None
        self._asked = set()

    def _first_row(self, path):
        """(first row name, its fields) of a data table as GetRowNames()[0] finds it, or None (no table, no row)."""
        from tkaread.fitting import plain, tablerows
        got = self.full.package(path)
        if not got:
            return None
        try:
            rows = tablerows.table_rows(got[0], got[1])
        except tablerows.ERRORS:
            return None
        if not rows:
            return None
        name, fields = next(iter(rows.items()))
        return str(name), plain(fields)

    def main_table(self):
        """DLC_MainTable as MergeDLCTable fills it: [(row name = pak name, Tables in lower case)] in pak list order. A pak
        whose name starts with TKA_DLC_ (any case) is a DLC: its /Game/DLC/<pak>/TKA_DLC_Table's first row name is the
        DLC's app id, accepted when SteamActor holds that id (LoadDLCList keeps the id of every DLC BIsDlcInstalled
        reports, the check takes it out of the list): an id of installed_dlc, each once (unknown: none, reported). Any
        other pak needs a row in /Game/Mod/<pak>/TKA_Mod_Table. A row of a name already there keeps its slot."""
        if self._main is None:
            self._main, seen, used = [], set(), set()
            for m in self.full.paks:
                name = os.path.splitext(os.path.basename(m.engine.replace("\\", "/")))[0]
                low = name.lower()
                if low.startswith(DLC_PREFIX.lower()):
                    row = self._first_row("/Game/DLC/%s/TKA_DLC_Table" % name)
                    if row is None:
                        continue
                    app = _atoi(row[0]) & 0xFFFFFFFF                      # _wtoi64, passed on as int32
                    app = app - (1 << 32) if app >= 1 << 31 else app
                    if self.dlc_installed is None:
                        if "appearance_dlc_unknown" not in self.problems:
                            self.problems.append("appearance_dlc_unknown")
                        continue
                    if app == 0 or app in used or app not in self.dlc_installed:
                        continue
                    used.add(app)
                elif low in seen:
                    continue
                else:
                    row = self._first_row("/Game/Mod/%s/TKA_Mod_Table" % name) if self._may_add(name) else None
                    if row is None:
                        continue
                if low in seen:
                    continue
                seen.add(low)
                self._main.append((name, [str(t).lower() for t in row[1].get("Tables") or []]))
        return self._main

    def _may_add(self, name):
        """Whether a mod pak can bring rows to a table read here (one of the asked Mod tables exists): a pak that cannot
        is left out of DLC_MainTable unread, its place changes no one else's order."""
        return any(self.full.exists("/Game/Mod/%s/%s" % (name, t)) for t in self._asked)

    def contributors(self, kind, table):
        """[(pak name, path of its table)] whose `table` (e.g. Mod_SkinTable) Load DLC merges for the Tables entry `kind`
        (e.g. Skin), in DLC_MainTable's order. MergeDLCTables reads /Game/DLC/… when the row name starts with TKA_DLC_
        (Load DLC's StartsWith is case sensitive), else /Game/Mod/…."""
        if table not in self._asked:
            self._asked.add(table)
            self._main = None
        out = []
        for name, tables in self.main_table():
            if kind.lower() not in tables:
                continue
            path = "/Game/%s/%s/%s" % ("DLC" if name.startswith(DLC_PREFIX) else "Mod", name, table)
            if self.full.exists(path):
                out.append((name, path))
        return out

    def close(self):
        self.reader.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
