"""Where these readers read packages from: the mod's pak first, then the game's paks (opened only when something is not
in the mod). A package is addressed by its game path (/Game/Mod/X/Y)."""
import re
import tkaread.converters  # noqa: F401
from tkaread.fitting import profile
from tkaread.formats.pak import GAME_CONTENT, PakError, PakFile

_REF = re.compile(r"^import:(.+) \(([^()]+)\)$")


def _paths(pf):
    return pf.paths()


class Sources:
    def __init__(self, mod_pak, game_paks, key_from):
        self.mod_pak, self.game_paks, self.key_from = mod_pak, list(game_paks or []), key_from
        self._mod = None
        self._game = None                     # [(PakFile, {path: key})], opened on first miss
        self._open_mod()

    def _open_mod(self):
        if self.mod_pak:
            with profile.step("pak_index", pak="mod"):
                pf = PakFile(self.mod_pak, self.key_from, hashes=False)
                self._mod = (pf, _paths(pf))

    def _open_game(self):
        self._game = []
        for p in self.game_paks:
            with profile.step("pak_index", pak="game"):
                try:
                    pf = PakFile(p, key_from=p, hashes=False)
                except PakError:
                    continue
                self._game.append((pf, _paths(pf)))

    @staticmethod
    def _stem(asset):
        return GAME_CONTENT + asset[len("/Game/"):] if isinstance(asset, str) and asset.startswith("/Game/") else None

    def exists(self, asset):
        """Whether a package is in the mod pak or the game paks (index lookup only, nothing is read)."""
        stem = self._stem(asset)
        if stem is None:
            return False
        if self._mod and stem + ".uasset" in self._mod[1]:
            return True
        if self._game is None:
            self._open_game()
        return any(stem + ".uasset" in keys for _pf, keys in self._game)

    def origin(self, asset):
        """"mod" or "game": where package() would read a package from (index lookup only), None when it is nowhere."""
        stem = self._stem(asset)
        if stem is None:
            return None
        if self._mod and stem + ".uasset" in self._mod[1]:
            return "mod"
        if self._game is None:
            self._open_game()
        return "game" if any(stem + ".uasset" in keys for _pf, keys in self._game) else None

    def package(self, asset):
        """(uasset, uexp, ubulk or None, "mod" | "game") of the package at a game path, or None."""
        with profile.step("pak_read"):
            return self._package(asset)

    def _package(self, asset):
        stem = self._stem(asset)
        if stem is None:
            return None
        if self._mod:
            r = self._read(self._mod, stem, "mod")
            if r:
                return r
        if self._game is None:
            self._open_game()
        for src in self._game:
            r = self._read(src, stem, "game")
            if r:
                return r
        return None

    @staticmethod
    def _read(src, stem, origin):
        pf, keys = src
        if stem + ".uasset" not in keys:
            return None
        ua = pf.read(keys[stem + ".uasset"])
        ue = pf.read(keys[stem + ".uexp"]) if stem + ".uexp" in keys else b""
        ub = pf.read(keys[stem + ".ubulk"]) if stem + ".ubulk" in keys else None
        return ua, ue, ub, origin

    def maps(self):
        """{name: game path} of the levels (.umap) in the game paks (index lookup only)."""
        if self._game is None:
            self._open_game()
        out = {}
        for _pf, keys in self._game:
            for k in keys:
                if k.endswith(".umap") and k.startswith(GAME_CONTENT):
                    out.setdefault(k.rsplit("/", 1)[-1][:-len(".umap")], "/Game/" + k[len(GAME_CONTENT):-len(".umap")])
        return out

    def map_package(self, asset):
        """(umap, uexp) of a level in the game paks, or None."""
        stem = self._stem(asset)
        if stem is None:
            return None
        if self._game is None:
            self._open_game()
        for pf, keys in self._game:
            if stem + ".umap" in keys:
                with profile.step("pak_read"):
                    return pf.read(keys[stem + ".umap"]), (pf.read(keys[stem + ".uexp"]) if stem + ".uexp" in keys
                                                           else b"")
        return None

    def overrides(self):
        """The packages (game paths) the mod pak replaces in the game paks, sorted: a mod read first shadows them."""
        if not self._mod:
            return []
        if self._game is None:
            self._open_game()
        game = set().union(*(keys for _pf, keys in self._game)) if self._game else set()
        return sorted("/Game/" + p[len(GAME_CONTENT):-len(".uasset")] for p in self._mod[1]
                      if p.endswith(".uasset") and p in game and p.startswith(GAME_CONTENT))

    def import_path(self, pkg, ref):
        return import_path(pkg, ref)

    def close(self):
        for pf, _k in ([self._mod] if self._mod else []) + (self._game or []):
            pf.close()
        self._mod, self._game = None, None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def full_name(im):
    """The name of an import as UE prints it: the FName number is a suffix (name SleeveLeft, number 3 = SleeveLeft_2)."""
    n = im.object_number
    return im.object_name + ("_%d" % (n - 1) if n else "")


def material_paths(mesh):
    """The material package of each slot of a read mesh (its own import; None for a slot without one)."""
    return [import_path(mesh.package, r) if r < 0 else None for r in mesh.materials]


def import_path(pkg, ref):
    """Package path of an import (index ref < 0): follow Outer up to the Package import."""
    seen = 0
    while ref < 0 and seen < 16 and -ref - 1 < len(pkg.imports):
        im = pkg.imports[-ref - 1]
        if im.class_name == "Package":
            return full_name(im)
        ref = im.outer
        seen += 1
    return None


def ref_paths(pkg, text):
    """Every package path an object reference text (import:boots-1 (SkeletalMesh)) can mean, distinct, in table order.
    The text carries the full name (with the FName number), so a plain name never matches a numbered import. A text
    that still knows its import index (fitting.tablerows.Ref) means exactly that import."""
    index = getattr(text, "import_index", None)
    if isinstance(index, int) and index < 0:
        p = import_path(pkg, index)
        return [p] if p else []
    m = _REF.match(text) if isinstance(text, str) else None
    if not m:
        return []
    out = []
    for k, im in enumerate(pkg.imports):
        if full_name(im) == m.group(1) and im.class_name == m.group(2):
            p = import_path(pkg, -(k + 1))
            if p and p not in out:
                out.append(p)
    return out


def ref_path(pkg, text):
    """Package path of an object reference text; None for export:… / None / unknown. The first match when several."""
    r = ref_paths(pkg, text)
    return r[0] if r else None
