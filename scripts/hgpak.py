"""Read HGPAK v2 archives of No Man's Sky (read only; flags 0 = uncompressed, else 64 KB zstd blocks).
  hgpak.py names <pak>...            -> print 'pak\tpath' for all names
  hgpak.py extract <pak> <path> <out>
A file is found by the MD5 of its lower-case path; the first entry of an archive is the list of its names.
"""
import sys, struct, hashlib, zstandard, os
BLK = 0x10000
class Pak:
    def __init__(s, p):
        s.f = open(p, 'rb'); h = s.f.read(0x30)
        assert h[:5] == b'HGPAK'
        _, s.n, s.nb, s.flags, s.data = struct.unpack('<5Q', h[8:])
        tab = s.f.read(32 * s.n)
        s.files = {}
        s.order = []
        for i in range(s.n):
            md5 = tab[i*32:i*32+16]; off, size = struct.unpack('<QQ', tab[i*32+16:i*32+32])
            s.files[md5] = (off, size); s.order.append((off, size))
        sizes = struct.unpack(f'<{s.nb}Q', s.f.read(8 * s.nb))
        s.blocks = []; pos = s.data
        for sz in sizes:
            s.blocks.append((pos, sz)); pos = (pos + sz + 15) & ~15
        s.dz = zstandard.ZstdDecompressor()
    def block(s, i):
        pos, sz = s.blocks[i]; s.f.seek(pos); b = s.f.read(sz)
        return b if sz == BLK else s.dz.decompress(b, max_output_size=BLK)
    def read_at(s, off, size):
        if s.flags == 0:
            s.f.seek(off); return s.f.read(size)
        rel = off - s.data; out = bytearray()
        while len(out) < size:
            bi, bo = divmod(rel + len(out), BLK)
            out += s.block(bi)[bo:bo + size - len(out)]
        return bytes(out)
    def names(s):
        off, size = min(s.order)
        return s.read_at(off, size).decode('utf-8', 'replace').split('\r\n')
    def read(s, path):
        off, size = s.files[hashlib.md5(path.lower().encode()).digest()]
        return s.read_at(off, size)
if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'names':
        for p in sys.argv[2:]:
            for n in Pak(p).names():
                if n: print(f'{os.path.basename(p)}\t{n}')
    elif cmd == 'extract':
        d = Pak(sys.argv[2]).read(sys.argv[3])
        os.makedirs(os.path.dirname(sys.argv[4]) or '.', exist_ok=True)
        open(sys.argv[4], 'wb').write(d)
