"""Where the game is (Steam libraries on Windows and Linux) and its folders: Mods/, ~mods/, the
workshop items, the app manifest (build id) and the save games (Windows, or the Proton prefix on Linux)."""
import glob, os, re, sys
from dataclasses import dataclass

APP_ID = "2254890"
APP_DIR = "TheKillingAntidote"        # steamapps/common/<APP_DIR>/<APP_DIR>/{Mods, Content/Paks}
FOLDERS = ("Mods", "~mods")


@dataclass
class GamePaths:
    root: str | None = None           # …/steamapps/common/TheKillingAntidote
    inner: str | None = None          # <root>/TheKillingAntidote
    mods: str | None = None           # <inner>/Mods - mods with a mod table, loaded by the game's mod loader
    tilde_mods: str | None = None     # <inner>/Content/Paks/~mods - paks that replace game files
    paks: str | None = None           # <inner>/Content/Paks - the game's own paks
    workshop: str | None = None       # <library>/steamapps/workshop/content/2254890
    appmanifest: str | None = None    # <library>/steamapps/appmanifest_2254890.acf
    library: str | None = None        # the Steam library that holds the game

    def folder(self, name):
        """Game folder for "Mods" / "~mods", or a subfolder of one ("~mods/Clothes": the engine mounts paks at any
        depth under Content/Paks). None when the game is not known."""
        base, sub = split_folder(name)
        d = {"Mods": self.mods, "~mods": self.tilde_mods}[base]
        return os.path.join(d, *sub) if d and sub else d

    def game_paks(self):
        return sorted(glob.glob(os.path.join(glob.escape(self.paks), "pakchunk*.pak"))) if self.paks else []


def split_folder(name):
    """"~mods/Clothes/Deep" -> ("~mods", ["Clothes", "Deep"]); ValueError for anything that is not a folder under Mods
    or ~mods (empty parts, . or .., another base)."""
    parts = str(name).replace("\\", "/").split("/")
    if parts[0] not in FOLDERS or any(p in ("", ".", "..") for p in parts[1:]):
        raise ValueError("not a mod folder: %r (Mods, ~mods or a subfolder of one)" % name)
    return parts[0], parts[1:]


def _parts(p, case=True):
    """The parts of an absolute path, normalized (.., doubled separators; with case: as the system compares names)."""
    p = os.path.normpath(os.path.abspath(p))
    return [x for x in re.split(r"[\\/]+", os.path.normcase(p) if case else p) if x]


def folder_of(game, path):
    """The mod folder a file is in, as a link names it ("~mods", "~mods/Clothes", "Mods/a/b"), or None when it is not
    under Mods or ~mods. Compared normalized: case and slashes as the system takes them (os.path.normcase), .. and
    doubled separators; the subfolders keep the spelling of the path given."""
    d = os.path.dirname(os.path.abspath(path))
    dp, shown = _parts(d), _parts(d, case=False)
    for base in FOLDERS:
        root = game.folder(base)
        if root and dp[:len(_parts(root))] == _parts(root):
            return "/".join([base] + shown[len(_parts(root)):])
    return None


def steam_roots():
    roots = []
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                roots.append(winreg.QueryValueEx(k, "SteamPath")[0])
        except OSError:
            pass
        roots.append(os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Steam"))
    else:
        home = os.path.expanduser("~")
        roots += [os.path.join(home, ".local", "share", "Steam"), os.path.join(home, ".steam", "steam"),
                  os.path.join(home, ".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam")]
    return roots


def library_folders(root):
    """The Steam root itself and every library in its steamapps/libraryfolders.vdf."""
    out = [root]
    try:
        with open(os.path.join(root, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return out
    out += [m.group(1).replace("\\\\", "\\") for m in re.finditer(r'"path"\s+"((?:[^"\\]|\\.)*)"', text)]
    return out


def normalize(path):
    """The game root for a folder the user picked - the root itself or its inner TheKillingAntidote folder; else None."""
    if not path:
        return None
    path = os.path.abspath(path)
    for cand in (path, os.path.dirname(path)):
        inner = os.path.join(cand, APP_DIR)
        if os.path.isdir(os.path.join(inner, "Content")) or os.path.isdir(os.path.join(inner, "Mods")):
            return cand
    return None


def find_game(roots=None):
    seen = set()
    for root in (steam_roots() if roots is None else roots):
        for lib in library_folders(root):
            key = os.path.normcase(os.path.realpath(lib))
            if key in seen:
                continue
            seen.add(key)
            game = normalize(os.path.join(lib, "steamapps", "common", APP_DIR))
            if game:
                return game
    return None


def paths(root, workshop=None):
    """GamePaths of a game root; the library is the folder above steamapps/common (where Steam put it)."""
    if not root:
        return GamePaths()
    inner = os.path.join(root, APP_DIR)
    common = os.path.dirname(root)
    steamapps = os.path.dirname(common) if os.path.basename(common).lower() == "common" else None
    lib = os.path.dirname(steamapps) if steamapps else None
    return GamePaths(root, inner, os.path.join(inner, "Mods"), os.path.join(inner, "Content", "Paks", "~mods"),
                     os.path.join(inner, "Content", "Paks"),
                     workshop or (os.path.join(steamapps, "workshop", "content", APP_ID) if steamapps else None),
                     os.path.join(steamapps, "appmanifest_%s.acf" % APP_ID) if steamapps else None, lib)


def build_id(appmanifest):
    """Steam build id of the installed game, from its app manifest."""
    try:
        with open(appmanifest, encoding="utf-8", errors="replace") as f:
            m = re.search(r'"buildid"\s+"(\d+)"', f.read())
        return m.group(1) if m else None
    except (OSError, TypeError):
        return None


def last_updated(appmanifest):
    """Unix time Steam last updated the installed game, from its app manifest."""
    try:
        with open(appmanifest, encoding="utf-8", errors="replace") as f:
            m = re.search(r'"LastUpdated"\s+"(\d+)"', f.read())
        return int(m.group(1)) if m else None
    except (OSError, TypeError):
        return None


_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])')


class VdfDict(dict):
    """A KeyValues block: keys as written, looked up without case as Valve's KeyValues does (clients write e.g.
    "MostRecent" or "mostrecent"); a later key that differs only in case replaces the earlier one."""

    def __init__(self):
        super().__init__()
        self._fold = {}

    def __setitem__(self, k, v):
        old = self._fold.get(k.lower())
        if old is not None and old != k:
            super().__delitem__(old)
        self._fold[k.lower()] = k
        super().__setitem__(k, v)

    def __getitem__(self, k):
        return super().__getitem__(self._fold.get(k.lower(), k) if isinstance(k, str) else k)

    def __contains__(self, k):
        return isinstance(k, str) and k.lower() in self._fold

    def get(self, k, default=None):
        return self[k] if k in self else default


def read_vdf(path):
    """A Valve KeyValues text file (.vdf, .acf) as nested VdfDicts (keys as written, looked up without case); None when
    it cannot be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    stack, cur, key = [], VdfDict(), None
    for m in _TOKEN.finditer(text):
        s, brace = m.group(1), m.group(2)
        if brace == "{":
            new = VdfDict()
            if key is not None:
                cur[key] = new
            stack.append(cur)
            cur, key = new, None
        elif brace == "}":
            if not stack:
                break
            cur, key = stack.pop(), None
        elif key is None:
            key = s.replace("\\\\", "\\")
        else:
            cur[key] = s.replace("\\\\", "\\")
            key = None
    return cur


def steam_client(library, roots=None):
    """The Steam installation the game's library belongs to: the root that is that library or lists it in
    steamapps/libraryfolders.vdf (its userdata and config hold the player's subscriptions); None if none does."""
    if not library:
        return None
    want = os.path.normcase(os.path.realpath(library))
    for root in (steam_roots() if roots is None else roots):
        if os.path.isdir(root) and any(os.path.normcase(os.path.realpath(l)) == want for l in library_folders(root)):
            return root
    return None


STEAM_ID_BASE = 76561197960265728


def steam_account(root):
    """The account id (SteamID3) of the user Steam signs in: config/loginusers.vdf's user with MostRecent 1, else the one
    with the latest timestamp; None when unknown."""
    users = (read_vdf(os.path.join(root, "config", "loginusers.vdf")) or {}).get("users") or {}
    best = None
    for sid, u in users.items():
        if not (isinstance(u, dict) and sid.isdigit()):
            continue
        rank = (u.get("MostRecent") == "1", int(u.get("timestamp") or 0) if str(u.get("timestamp") or "0").isdigit() else 0)
        if best is None or rank > best[0]:
            best = (rank, int(sid) - STEAM_ID_BASE)
    return best[1] if best and best[1] > 0 else None


def saves_dir(gp, platform=None):
    """The game's SaveGames folder: %LOCALAPPDATA% on Windows, the Proton prefix of the game's library on Linux."""
    platform = platform or sys.platform
    tail = ("TheKillingAntidote", "Saved", "SaveGames")
    if platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        return os.path.join(base, *tail) if base else None
    if not gp.library:
        return None
    return os.path.join(gp.library, "steamapps", "compatdata", APP_ID, "pfx", "drive_c", "users", "steamuser",
                        "AppData", "Local", *tail)


def same_volume(a, b):
    """True when both paths are on one file system (hard links possible). st_dev is the volume serial on Windows."""
    def dev(p):
        while p and not os.path.exists(p):
            p = os.path.dirname(p)
        return os.stat(p).st_dev
    try:
        return dev(os.path.abspath(a)) == dev(os.path.abspath(b))
    except OSError:
        return False
