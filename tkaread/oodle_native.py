"""Oodle decoding through the native library next to this package (a C entry point around oozextract, pure Rust),
loaded through ctypes.

The converters (copied from AltUI) decode Oodle in pak11_extract.oodle(): through a module named oodle_native when there
is one, else oodle_kraken.decompress(), raising oodle_kraken.OodleError. AltUI's oodle_kraken.py is not included;
tkaread/converters/__init__.py registers this module under both names, so there is one decoder: this one.

oozextract instead of ooz (C++): ooz says of itself "not fuzz safe, please trust the input", and mod paks are
downloads from strangers. A broken block here is an error, not memory corruption.

Library: tkaoodle.dll / libtkaoodle.so in tkaread/native/. Without it no Oodle-compressed pak can be read: the self
test (check()) fails then. Licences: see the notices that come with this package."""
import os, sys


class OodleError(Exception):
    pass


ABI = 1
# tkaread/data/oodle_selftest.pak (AltUI's kraken_fixture.pak: seeded synthetic files packed by UnrealPak with Oodle)
SELFTEST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "oodle_selftest.pak")
SELFTEST_SHA = {
    "/text.bin": "4b0e0185a62206bc80697e8e3d867344567d60c1421ee5f2d58dd12c127cc659",     # Huffman + LZ mode 1
    "/skew.bin": "97c1f72bc1f2ddc0cb41aadd20257c44d1896892fa70e838b7e3614dec846662",     # entropy-only Huffman
    "/runs.bin": "3ac13dbbaf1269b3cecac3e91becb43a90fad6314a89e1aeff831d8a406410d0",     # entropy-only RLE
    "/zeros.bin": "3755862355e2e7d0e0dc0f6b98a89978c0710890982862dd17975829e35be6b4",    # memset quantum
    "/big.bin": "1cbb3c19141a962d525dd4f7d9c3ff42f9d3da4dad76778f2bdc29eb1ab26eea",      # three 64 KB pak blocks
    "/random.bin": "6edadfa6c36eeb17804813b6f6266cd090f639fb02452493d73073bbe8e7208d",   # stored uncompressed
}
NAME = "tkaoodle.dll" if sys.platform == "win32" else "libtkaoodle.so"
_lib = None   # None: not looked up yet; False: not there (or switched off)
reason = ""   # why the native decoder is not used (status() and the self test say it)


def lib_path():
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "tkaread", "native", NAME)


def _load():
    global _lib, reason
    if _lib is not None:
        return _lib
    _lib = False
    p = lib_path()
    if not os.path.isfile(p):
        reason = "not built (%s)" % NAME
        return _lib
    try:
        import ctypes
        lib = ctypes.CDLL(p)
        lib.tka_oodle_abi.restype = ctypes.c_int
        if lib.tka_oodle_abi() != ABI:
            reason = "%s has another interface (%d, wanted %d)" % (NAME, lib.tka_oodle_abi(), ABI)
            return _lib
        lib.tka_oodle_decompress.restype = ctypes.c_int64
        lib.tka_oodle_decompress.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t]
        _lib = lib
    except (OSError, AttributeError) as e:
        reason = "%s cannot be loaded: %s" % (NAME, e)
    return _lib


def available():
    return bool(_load())


def decompress(src, usz):
    """One Oodle block -> its usz uncompressed bytes; OodleError when the block is not valid."""
    import ctypes
    lib = _load()
    if not lib:
        raise OodleError("Oodle decoder not available: " + reason)
    out = ctypes.create_string_buffer(usz)
    r = lib.tka_oodle_decompress(bytes(src), len(src), out, usz)
    if r != usz:
        raise OodleError("Oodle block rejected (%d of %d bytes)" % (r, usz))
    return out.raw


def status():
    """"native (oozextract)" or "missing (<why>)"."""
    return "native (oozextract)" if available() else "missing (%s)" % reason


def check():
    """{key: matches} for every file of the self-test pak, decoded through the converters' path."""
    import hashlib
    from tkaread.formats.pak import PakFile
    with PakFile(SELFTEST) as pf:
        return {e.key: hashlib.sha256(pf.read(e.key)).hexdigest() == SELFTEST_SHA.get(e.key) for e in pf.entries}
