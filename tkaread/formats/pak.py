"""Reading a mod pak: its entries with paths relative to the game root, their sizes and stored hashes. A thin layer over
the converters' reader (pakio: v11 and old v3..v8 paks), so that paks are read the same way as AltUI reads them."""
import gc, hashlib, os, struct, warnings
from dataclasses import dataclass
import tkaread.converters  # noqa: F401  (puts the converters on sys.path)
from pakio import open_pak, norm_key

GAME_CONTENT = "TheKillingAntidote/Content/"
_collect = gc.collect


def set_collector(fn):
    """What frees garbage after a failed read (default: gc.collect). A program whose threads must not run the
    collector themselves sets its own."""
    global _collect
    _collect = fn if fn is not None else gc.collect


def _native_aes():
    """pak11_extract.aes (AES-256-ECB of the game's encrypted paks) through pycryptodomex when it is there: the reader
    falls back to pure Python without `cryptography` (1.5 s for each opening of the game's index; same bytes)."""
    import pak11_extract
    pure = pak11_extract.aes
    try:
        from Cryptodome.Cipher import AES
    except ImportError:
        return pure, pure

    def aes(b, key):
        return AES.new(key, AES.MODE_ECB).decrypt(b)
    pak11_extract.aes = aes
    return pure, aes


PURE_AES, AES = _native_aes()


class PakError(Exception):
    pass


@dataclass
class PakEntry:
    key: str          # as the pak stores it (relative to the mount point)
    path: str         # relative to the game root: TheKillingAntidote/Content/...
    size: int         # uncompressed
    sha1: str = ""    # SHA-1 the pak keeps for the stored data ("" when unknown)
    stored: int = None    # bytes in the pak (compressed); None when unknown


_GAME_KEYS = {}   # game pak path -> AES key of the installed game


def game_key(game_pak):
    """The installed game's pak key (read from its exe by the converters' reader), or None."""
    if game_pak not in _GAME_KEYS:
        try:
            import pak11_extract
            with pak11_extract.Pak(game_pak) as pk:
                _GAME_KEYS[game_pak] = pk.key
        except (SystemExit, Exception):
            _GAME_KEYS[game_pak] = None
    return _GAME_KEYS[game_pak]


def _open(path, key=None):
    try:
        if key:
            import pak11_extract
            return pak11_extract.Pak(path, key)
        return open_pak(path)
    except (SystemExit, Exception) as e:
        msg = str(e) if isinstance(e, SystemExit) else "%s: %s" % (type(e).__name__, e)
        _close_from(e.__traceback__)   # the reader opened the file before it failed: close it (Windows locks open files)
        e = None
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", ResourceWarning)
            _collect()                 # a failed reader's open file is freed now
        raise PakError(msg) from None


def _close_from(tb):
    """Close files the frames of a failed reader still hold (the reader object's .f, or a bare file)."""
    import io
    while tb is not None:
        for v in list(tb.tb_frame.f_locals.values()):
            f = getattr(v, "f", None) if not isinstance(v, io.IOBase) else v
            if isinstance(f, io.IOBase):
                try:
                    f.close()
                except Exception:
                    pass
        tb = tb.tb_next


class PakFile:
    def __init__(self, path, key_from=None, hashes=True):
        """key_from: a pak of the installed game - a mod pak encrypted with the game's key is read with that key.
        hashes=False: entries without their SHA-1 ("": it is read from in front of each entry's data, one seek per
        entry), made only when asked for; paths() is what readers that only look packages up need (fitting.sources)."""
        self.path = path
        self.hashes = hashes
        try:
            self._pk = _open(path)
        except PakError as e:
            key = game_key(key_from) if key_from and "encrypted" in str(e) else None
            if not key:
                raise
            self._pk = _open(path, key)
        try:
            self.mount = self._pk.mount
            self.version = getattr(self._pk, "ver", None)
            self.encrypted = bool(getattr(self._pk, "enc", 0))
            self._entries = [self._entry(k) for k in self._pk.files] if hashes else None
        except Exception as e:
            self.close()
            raise PakError("index: %s: %s" % (type(e).__name__, e)) from None

    @property
    def entries(self):
        if self._entries is None:
            self._entries = [self._entry(k) for k in self._pk.files]
        return self._entries

    def paths(self):
        """{path below the game root: entry key} of every entry (nothing read but the index)."""
        return {norm_key(self.mount, k): k for k in self._pk.files}

    def _entry(self, key):
        pk = self._pk
        if hasattr(pk, "entry"):                        # v11
            en = pk.entry(pk.files[key])
            size, sha1, stored = en["usz"], "", en["sz"]
            if not en["encr"] and self.hashes:
                pk.f.seek(en["off"] + 28)
                sha1 = pk.f.read(20).hex()
        else:                                           # v3..v8: (offset, size, compression, blocks)
            size, sha1, stored = self._v3_header(key)
            if not self.hashes:
                sha1 = ""
        return PakEntry(key, norm_key(self.mount, key), size, sha1, stored)

    def _v3_header(self, key):
        """(unpacked size, SHA-1 of the stored data, stored size) from the entry header in front of an old pak's data:
        offset, size, unpacked size, compression (int32), a timestamp in version 1, then the hash."""
        pk = self._pk
        eoff = pk.files[key][0]
        pk.f.seek(eoff)
        h = pk.f.read(56)
        stored, usize = struct.unpack("<QQ", h[8:24])
        at = 28 + (8 if getattr(pk, "ver", 3) <= 1 else 0)
        return usize, h[at:at + 20].hex(), stored

    def lazy(self, key):
        """Random access to one entry without unpacking all of it: only the compression blocks a read touches are
        unpacked (Oodle in pure Python is slow; a texture's header is a few KB of a file of many MB)."""
        return LazyEntry(self, key)

    def read(self, key):
        try:
            return self._pk.read(key)
        except SystemExit as e:
            raise PakError(str(e)) from None

    def close(self):
        f = getattr(self._pk, "f", None)
        if f is not None:
            f.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def asset_path(path):
    """TheKillingAntidote/Content/X/Y.uasset -> /Game/X/Y; None outside Content."""
    if not path.startswith(GAME_CONTENT):
        return None
    return "/Game/" + os.path.splitext(path[len(GAME_CONTENT):])[0]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class LazyEntry:
    def __init__(self, pakfile, key):
        self.pf, self.key = pakfile, key
        pk = pakfile._pk
        self._full = None
        self._blocks = {}
        if not hasattr(pk, "entry"):                    # old paks: zlib or stored, by block as well
            eoff, esz, comp, blocks = pk.files[key]
            hdr = 53 + (len(blocks) * 16 + 4 if comp else 0)
            first = blocks[0][0] if blocks else 0
            rel = bool(blocks) and first < eoff         # block offsets absolute or entry-relative
            self.en = {"off": eoff, "hdr": hdr, "comp": comp, "usz": pakfile._v3_header(key)[0], "encr": 0, "v3": True,
                       "blocks": [((a + eoff) if rel else a, (b + eoff) if rel else b) for a, b in blocks]}
            self.size = self.en["usz"]
            if comp:
                self.en["bs"] = len(self._v3_block(0)) or 65536
            return
        self.en = pk.entry(pk.files[key])
        self.size = self.en["usz"]
        if self.en["encr"]:
            self._full = pakfile.read(key)

    def _v3_block(self, i):
        import zlib
        a, z = self.en["blocks"][i]
        self.pf._pk.f.seek(a)
        return zlib.decompress(self.pf._pk.f.read(z - a))

    def _block(self, i):
        if self.en.get("v3"):
            b = self._blocks.get(i)
            if b is None:
                if len(self._blocks) > 64:
                    self._blocks.clear()
                b = self._blocks[i] = self._v3_block(i)
            return b
        b = self._blocks.get(i)
        if b is None:
            import zlib
            import pak11_extract
            pk, en = self.pf._pk, self.en
            a, z = en["blocks"][i]
            pk.f.seek(en["off"] + a)
            d = pk.f.read(z - a)
            want = min(en["bs"], en["usz"] - i * en["bs"])
            m = pk.comps[en["comp"] - 1]
            b = zlib.decompress(d) if m == "Zlib" else pak11_extract.oodle(d, want) if m == "Oodle" else None
            if b is None:
                raise PakError("compression %s" % m)
            if len(self._blocks) > 64:
                self._blocks.clear()
            self._blocks[i] = b
        return b

    def read(self, off, n):
        if off >= self.size or n <= 0:
            return b""
        n = min(n, self.size - off)
        if self._full is not None:
            return self._full[off:off + n]
        en = self.en
        if not en["comp"]:
            self.pf._pk.f.seek(en["off"] + en["hdr"] + off)
            return self.pf._pk.f.read(n)
        bs = en["bs"]
        out = []
        i, pos = off // bs, off
        while pos < off + n:
            blk = self._block(i)
            start = pos - i * bs
            take = min(len(blk) - start, off + n - pos)
            out.append(blk[start:start + take])
            pos += take
            i += 1
        return b"".join(out)
