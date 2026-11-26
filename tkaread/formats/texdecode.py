"""Cooked texture levels as PIL images: the block formats through texture2ddecoder, BGRA / RGBA / G8 directly, half
floats clamped to 0..1, a cube's faces side by side."""
import struct

DECODERS = {"PF_DXT1": "decode_bc1", "PF_DXT3": "decode_bc2", "PF_DXT5": "decode_bc3", "PF_BC4": "decode_bc4",
            "PF_BC5": "decode_bc5", "PF_BC7": "decode_bc7"}


def decode(fmt, w, h, data):
    """Mip bytes -> PIL image (RGBA). None for formats not handled."""
    from PIL import Image
    if fmt == "PF_B8G8R8A8":
        return Image.frombytes("RGBA", (w, h), data[:w * h * 4], "raw", "BGRA")
    if fmt == "PF_R8G8B8A8":
        return Image.frombytes("RGBA", (w, h), data[:w * h * 4])
    if fmt == "PF_G8":
        return Image.frombytes("L", (w, h), data[:w * h]).convert("RGBA")
    name = DECODERS.get(fmt)
    if not name:
        return None
    import texture2ddecoder
    fn = getattr(texture2ddecoder, name, None)
    if fn is None:
        return None
    bw, bh = max(4, (w + 3) // 4 * 4), max(4, (h + 3) // 4 * 4)
    raw = fn(data, bw, bh)
    im = Image.frombytes("RGBA", (bw, bh), raw, "raw", "BGRA")
    if fmt == "PF_BC5":                           # two channels: show them as a normal map (blue full)
        r, g, _b, _a = im.split()
        im = Image.merge("RGBA", (r, g, Image.new("L", im.size, 255), Image.new("L", im.size, 255)))
    return im.crop((0, 0, w, h)) if (bw, bh) != (w, h) else im


def decode_level(fmt, w, h, data):
    """decode(), and PF_FloatRGBA clamped to 0..1 (a picture only shows it; the values are the cooked halves)."""
    if fmt == "PF_FloatRGBA":
        from PIL import Image
        n = w * h * 4
        if len(data) < n * 2:
            return None
        vals = struct.unpack("<%de" % n, data[:n * 2])
        return Image.frombytes("RGBA", (w, h), bytes(int(round(max(0.0, min(1.0, v)) * 255)) if v == v else 0 for v in vals))
    return decode(fmt, w, h, data)


def faces(fmt, w, h, data, count, size=None):
    """A level as one image: decode_level, or for a cube the faces (data split in `count`) decoded and put side by side; size:
    (w, h) of a face to crop to (the cook records a block format's 2x2 and 1x1 as 4x4). None when one cannot be decoded."""
    n = len(data) // count
    out = []
    for i in range(count):
        im = decode_level(fmt, w, h, data[i * n:(i + 1) * n])
        if im is None:
            return None
        if size and im.size != size:
            im = im.crop((0, 0) + size)
        out.append(im)
    if count == 1:
        return out[0]
    from PIL import Image
    strip = Image.new("RGBA", (out[0].width * count, out[0].height))
    for i, im in enumerate(out):
        strip.paste(im.convert("RGBA"), (i * out[0].width, 0))
    return strip
