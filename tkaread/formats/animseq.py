"""Bone tracks of a cooked UE 4.27 AnimSequence (codec AnimCompress_PerTrackCompression): reading, and dropping tracks without re-encoding (drop_tracks, own code, layout as below).

Read part of AltUI's jasonanim.py (same author), the layout UE Viewer reads in
UAnimSequence4::SerializeCompressedData3; the writer and the retargeting of that script are not part of this module.
The decoding follows the engine (AnimEncoding_PerTrackCompression.cpp, AnimEncoding.h, AnimationCompression.h of
UE 4.27).

Export data of an AnimSequence after the tagged properties:
  int32 bHasGuid (0) | FGuid SkeletonGuid | FStripDataFlags (2 bytes) | int32 bSerializeCompressedData (1)
  int32 CompressedRawDataSize | TArray<int32> CompressedTrackToSkeletonMapTable | TArray<FName> CompressedCurveNames
  int32 NumBytes | int32 bUseBulkDataForLoad (0) | NumBytes: [int32 TrackOffsets][int32 ScaleOffsets][uint8 ByteStream]
  FString BoneCodecDDCHandle | FString CurveCodecPath | TArray<uint8> CompressedCurveByteStream
  int32 CompressedNumFrames | uint8 KeyEncodingFormat, TranslationFormat, RotationFormat, ScaleFormat
  int32 ByteStream_Num, TrackOffsets_Num, ScaleOffsets_Num, ScaleStripSize | (rest kept as tail)
Per track: TrackOffsets[2t] translation, [2t+1] rotation, ScaleOffsets[t] scale. Each points at a uint32 header (format <<
28 | component mask << 24 | key count), for IntervalFixed32 min/range per masked component, the keys, align 4, with mask
bit 8 a frame table (uint8 when NumFrames < 256, else uint16), align 4.

What an offset of -1 means is the engine's (GetBoneAtomTranslation / Rotation / Scale): zero translation, identity
rotation, zero scale (the compressor writes -1 for a scale track only when its keys are near (0, 0, 0), i.e. in an additive
delta). A sequence without ScaleOffsets has no scale data: the engine leaves the pose's scale (frame() gives None)."""
import math, struct
import tkaread.converters  # noqa: F401
import uasset_props as up
from tkaread.formats import props

READER_VERSION = 1
ACF_NONE, ACF_F96, ACF_FIX48, ACF_IF32, ACF_FIX32, ACF_FL32, ACF_IDENT = range(7)   # AnimationCompressionFormat
AKF_PER_TRACK = 2   # AnimationKeyFormat: ConstantKeyLerp, VariableKeyLerp, PerTrackCompression
IDENTITY = (0.0, 0.0, 0.0, 1.0)
ZERO = (0.0, 0.0, 0.0)


class AnimError(ValueError):
    """The package is not an AnimSequence this reader understands, or its data is damaged."""


MAX_FRAMES = 1000000                      # like the track and curve counts: a corrupt count must not stall the scan


def _al(v, a=4):
    return (v + a - 1) // a * a


# ---------------------------------------------------------------- keys
def _restore_w(x, y, z):
    w2 = 1.0 - (x * x + y * y + z * z)
    return (x, y, z, math.sqrt(w2) if w2 > 0 else 0.0)


def _quat_fl32(d):
    def f(bits):
        return struct.unpack("<f", struct.pack("<I", bits & 0xFFFFFFFF))[0]
    X = d >> 21; Y = (d >> 10) & 0x7FF; Z = d & 0x3FF
    x = f(((((X >> 7) & 7) + 123) << 23) | (((X & 0x7F) | (32 * (X & 0xFFFFFC00))) << 16))
    y = f(((((Y >> 7) & 7) + 123) << 23) | (((Y & 0x7F) | (32 * (Y & 0xFFFFFC00))) << 16))
    z = f(((((Z >> 6) & 7) + 123) << 23) | (((Z & 0x3F) | (32 * (Z & 0xFFFFFE00))) << 17))
    return _restore_w(x, y, z)


def _read_track(b, off, kind, num_frames):
    """(keys, frame indices or None) of one track; kind 'r' = quaternion, 't' / 's' = vector."""
    info = struct.unpack_from("<I", b, off)[0]; p = off + 4
    fmt, mask, n = info >> 28, (info >> 24) & 0xF, info & 0xFFFFFF
    if n < 1:
        raise AnimError("track at %d has no keys" % off)
    mins = [0.0, 0.0, 0.0]; rng = [0.0, 0.0, 0.0]
    if fmt == ACF_IF32:
        for c in range(3):
            if mask & (1 << c):
                mins[c], rng[c] = struct.unpack_from("<ff", b, p); p += 8
    keys = []
    for _ in range(n):
        if fmt in (ACF_NONE, ACF_F96):
            if kind == "r":                        # always three floats (VectorLoadFloat3)
                x, y, z = struct.unpack_from("<fff", b, p); p += 12; keys.append(_restore_w(x, y, z))
            elif mask & 7:                         # only the masked components, the others 0 (Float96KeyBytesMinusOne)
                v = [0.0, 0.0, 0.0]
                for c in range(3):
                    if mask & (1 << c):
                        v[c] = struct.unpack_from("<f", b, p)[0]; p += 4
                keys.append(tuple(v))
            else:
                keys.append(struct.unpack_from("<fff", b, p)); p += 12
        elif fmt == ACF_FIX48:                     # rotation (u - 32767) / 32767, vectors u - 255 (engine: BiasTransData)
            out = [0.0, 0.0, 0.0]
            for c in range(3):
                if (mask & 7) == 0 or mask & (1 << c):
                    u = struct.unpack_from("<H", b, p)[0]; p += 2
                    out[c] = (u - 32767) * 3.0518509475997192e-5 if kind == "r" else (u - 255) * 1.0
            keys.append(_restore_w(*out) if kind == "r" else tuple(out))
        elif fmt == ACF_IF32:
            d = struct.unpack_from("<I", b, p)[0]; p += 4
            if kind == "r":
                X, Y, Z = d >> 21, (d >> 10) & 0x7FF, d & 0x3FF   # FQuatIntervalFixed32NoW: X 11, Y 11, Z 10 bits
                keys.append(_restore_w((X - 1023) / 1023.0 * rng[0] + mins[0], (Y - 1023) / 1023.0 * rng[1] + mins[1],
                                       (Z - 511) / 511.0 * rng[2] + mins[2]))
            else:
                X, Y, Z = d & 0x3FF, (d >> 10) & 0x7FF, d >> 21   # FVectorIntervalFixed32NoW: X 10, Y 11, Z 11 bits
                keys.append(((X - 511) / 511.0 * rng[0] + mins[0], (Y - 1023) / 1023.0 * rng[1] + mins[1],
                             (Z - 1023) / 1023.0 * rng[2] + mins[2]))
        elif fmt == ACF_FIX32 and kind == "r":
            d = struct.unpack_from("<I", b, p)[0]; p += 4
            X, Y, Z = d >> 21, (d >> 10) & 0x7FF, d & 0x3FF
            keys.append(_restore_w((X - 1023) / 1023.0, (Y - 1023) / 1023.0, (Z - 511) / 511.0))
        elif fmt == ACF_FL32 and kind == "r":
            keys.append(_quat_fl32(struct.unpack_from("<I", b, p)[0])); p += 4
        elif fmt == ACF_IDENT:
            keys.append(IDENTITY if kind == "r" else ZERO)
        else:
            raise AnimError("track format %d (%s) not supported" % (fmt, kind))
    p = _al(p)
    times = None
    if mask & 8 and n > 1:
        if num_frames < 256:
            times = list(b[p:p + n])
        else:
            times = list(struct.unpack_from("<%dH" % n, b, p))
        if len(times) != n:
            raise AnimError("frame table of the track at %d is cut off" % off)
    return keys, times


def _index(rel, num_keys, times, num_frames):
    """(key 0, key 1, alpha) at a relative position 0..1 (AnimEncoding::TimeToIndex, linear interpolation; with a frame
    table the variant that searches it with FindLowKeyIndex)."""
    if num_keys < 2 or rel <= 0.0:
        return 0, 0, 0.0
    last = num_keys - 1
    if rel >= 1.0:
        return last, last, 0.0
    if times is None:
        pos = rel * last
        i0 = min(int(math.floor(pos)), last)
        return i0, min(i0 + 1, last), pos - math.floor(pos)
    total = num_frames - 1
    frame_pos = rel * total
    floor = max(0, min(int(frame_pos), total - 1))
    est = max(0, min(int(rel * last), last))
    if times[est] <= floor:
        low = last
        for i in range(est + 1, last + 1):
            if times[i] > floor:
                low = i - 1
                break
    else:
        low = 0
        for i in range(est - 1, 0, -1):
            if times[i] <= floor:
                low = i
                break
    high = min(low + 1, last)
    delta = max(times[high] - times[low], 1)
    return low, high, (frame_pos - times[low]) / delta


def _lerp(a, b, u):
    return tuple(x + (y - x) * u for x, y in zip(a, b))


def _fast_lerp(a, b, u):
    """FQuat::FastLerp then normalized (GetBoneAtomRotation)."""
    bias = 1.0 if sum(x * y for x, y in zip(a, b)) >= 0 else -1.0
    q = tuple(y * u + x * bias * (1.0 - u) for x, y in zip(a, b))
    n = math.sqrt(sum(c * c for c in q))
    return tuple(c / n for c in q) if n > 1e-12 else IDENTITY


def _fstr(b, p):
    n, = struct.unpack_from("<i", b, p); p += 4
    if n < 0:
        if p - 2 * n > len(b):
            raise AnimError("string cut off")
        return b[p:p - 2 * n].decode("utf-16-le").rstrip("\0"), p - 2 * n
    if p + n > len(b):
        raise AnimError("string cut off")
    return b[p:p + n].decode("latin1").rstrip("\0"), p + n


# ---------------------------------------------------------------- the sequence
class Anim:
    """The compressed bone data of one AnimSequence export. Fields: name, props (its tagged properties), skeleton (the
    package path of its Skeleton, or None), additive_type ("AAT_None" when not set), retarget_source (an FName, "None"),
    retarget_pose (RetargetSourceAssetReferencePose: [10 floats] per skeleton bone, or None), num_frames, track_map
    (skeleton bone index per track, CompressedTrackToSkeletonMapTable), curve_names, codec, key_encoding, formats,
    has_scale, and the raw parts (head: the export data up to the native part, track_offsets, scale_offsets,
    scale_strip, stream, tail) for tools that rewrite the block."""

    @property
    def additive(self):
        return self.additive_type not in (None, "", "AAT_None")

    def _keys(self, t, kind):
        k = (t, kind)
        if k not in self._decoded:
            if kind == "s":
                off = self.scale_offsets[t]
            else:
                off = self.track_offsets[2 * t + (1 if kind == "r" else 0)]
            if off < 0:
                self._decoded[k] = None
            else:
                try:
                    self._decoded[k] = _read_track(self.stream, off, kind, self.num_frames)
                except (struct.error, IndexError, ValueError) as e:
                    raise AnimError("track %d (%s) of %s: %s" % (t, kind, self.name, e)) from e
        return self._decoded[k]

    def _value(self, t, kind, rel):
        got = self._keys(t, kind)
        if got is None:
            return IDENTITY if kind == "r" else ZERO
        keys, times = got
        i0, i1, u = _index(rel, len(keys), times, self.num_frames)
        if i0 == i1:
            if kind == "r":                       # the engine normalizes the single key too
                q = keys[i0]
                n = math.sqrt(sum(c * c for c in q))
                return tuple(c / n for c in q) if n > 1e-12 else IDENTITY
            return tuple(keys[i0])
        return _fast_lerp(keys[i0], keys[i1], u) if kind == "r" else _lerp(keys[i0], keys[i1], u)

    def frame(self, i):
        """[(translation, rotation (x, y, z, w), scale or None)] per track at frame i (0 <= i < num_frames): the engine's
        values at the time of that frame, scale None when the sequence has no scale data. Each track is decoded once."""
        if not isinstance(i, int) or not 0 <= i < self.num_frames:
            raise AnimError("frame %r is not in 0..%d" % (i, self.num_frames - 1))
        rel = i / (self.num_frames - 1) if self.num_frames > 1 else 0.0
        return [(self._value(t, "t", rel), self._value(t, "r", rel), self._value(t, "s", rel) if self.has_scale else None)
                for t in range(len(self.track_map))]

    def track(self, t):
        """(translations, rotations, scales or None) of track t in every frame."""
        if not 0 <= t < len(self.track_map):
            raise AnimError("track %r is not in 0..%d" % (t, len(self.track_map) - 1))
        rels = [i / (self.num_frames - 1) if self.num_frames > 1 else 0.0 for i in range(self.num_frames)]
        return ([self._value(t, "t", r) for r in rels], [self._value(t, "r", r) for r in rels],
                [self._value(t, "s", r) for r in rels] if self.has_scale else None)


def _export(ua, ue):
    d, names, imps, exps, _th = up.read_summary_bytes(ua)
    for i, e in enumerate(exps):
        if up.clsname(e[1], imps, exps) == "AnimSequence":
            return names, imps, exps, i
    raise AnimError("no AnimSequence export in the package")


def _import_path(imps, ref):
    """Package path of an import (index < 0), following Outer to the Package import."""
    seen = 0
    while isinstance(ref, int) and ref < 0 and -ref - 1 < len(imps) and seen < 16:
        im = imps[-ref - 1]
        if im[1] == "Package":
            return im[3]
        ref = im[2]
        seen += 1
    return None


def _transforms(value):
    out = []
    for x in value or []:
        if isinstance(x, dict) and "qx" in x:
            out.append(tuple(float(x[k]) for k in ("qx", "qy", "qz", "qw", "tx", "ty", "tz", "sx", "sy", "sz")))
        elif isinstance(x, dict) and {"Rotation", "Translation", "Scale3D"} <= set(x):
            r, t, s = x["Rotation"], x["Translation"], x["Scale3D"]
            out.append((r["x"], r["y"], r["z"], r["w"], t["x"], t["y"], t["z"], s["x"], s["y"], s["z"]))
        else:
            raise AnimError("RetargetSourceAssetReferencePose in a form this reader does not know")
    return out


def read(ua, ue):
    """The bone data of the AnimSequence in a package (.uasset, .uexp bytes) -> Anim. AnimError for anything else, for a
    key encoding other than PerTrackCompression, bulk data, or damaged / cut-off data."""
    try:
        return _read(ua, ue)
    except AnimError:
        raise
    except (struct.error, IndexError, ValueError, KeyError, TypeError, UnicodeDecodeError) as e:
        raise AnimError("unreadable AnimSequence: %s" % e) from e


def _read(ua, ue):
    names, imps, exps, ei = _export(ua, ue)
    name, _cls, _sup, _outer, size, soff = exps[ei]
    allb = ua + ue
    if soff < 0 or size <= 0 or soff + size > len(allb):
        raise AnimError("the export reaches past the end of the package (%d + %d > %d)" % (soff, size, len(allb)))
    data = allb[soff:soff + size]
    a = Anim()
    a.name, a._decoded = name, {}
    a.props, r = props.read_props(data, names, imps, exps, AnimError)
    p = r.p
    a.head = data[:p]
    sk = a.props.get("Skeleton")
    a.skeleton = None
    if isinstance(sk, str) and sk.startswith("import:"):
        raw = struct.unpack_from("<i", data, _prop_value_at(data, names, imps, exps, "Skeleton"))[0]
        a.skeleton = _import_path(imps, raw)
    a.additive_type = a.props.get("AdditiveAnimType") or "AAT_None"
    a.retarget_source = a.props.get("RetargetSource") or "None"
    a.retarget_pose = _transforms(a.props["RetargetSourceAssetReferencePose"]) \
        if a.props.get("RetargetSourceAssetReferencePose") else None
    guid, = struct.unpack_from("<i", data, p)
    a.skeleton_guid, a.strip = data[p + 4:p + 20], data[p + 20:p + 22]
    ser, = struct.unpack_from("<i", data, p + 22)
    if guid != 0 or ser != 1:
        raise AnimError("unexpected AnimSequence layout (guid %d, compressed %d)" % (guid, ser))
    a.at = {}
    p += 26
    a.at["raw"] = p
    a.raw_size, n = struct.unpack_from("<ii", data, p); p += 8
    if not 0 <= n <= 100000:
        raise AnimError("track count %d" % n)
    a.track_map = list(struct.unpack_from("<%di" % n, data, p)); p += 4 * n
    a.at["curves"] = p
    n, = struct.unpack_from("<i", data, p); p += 4
    if not 0 <= n <= 100000:
        raise AnimError("curve count %d" % n)
    a.curve_names = []
    for k in range(n):
        ni, num = struct.unpack_from("<ii", data, p + 8 * k)
        if not 0 <= ni < len(names):                # as skelasset's FName: a bad index is an error, not a name
            raise AnimError("curve name index %d of %d names" % (ni, len(names)))
        a.curve_names.append(names[ni] + ("_%d" % (num - 1) if num else ""))
    p += 8 * n
    a.at["nbytes"] = p
    nbytes, bulk = struct.unpack_from("<ii", data, p); p += 8
    if bulk:
        raise AnimError("bulk anim data not supported")
    if nbytes < 0 or p + nbytes > len(data):
        raise AnimError("the byte stream is cut off")
    buf = data[p:p + nbytes]; p += nbytes
    a.at["after_buf"] = p
    a.codec, p = _fstr(data, p)
    a.curve_codec, p = _fstr(data, p)
    n, = struct.unpack_from("<i", data, p)
    if n < 0 or p + 4 + n > len(data):
        raise AnimError("the curve bytes are cut off")
    a.curve_bytes = data[p + 4:p + 4 + n]; p += 4 + n
    a.num_frames, = struct.unpack_from("<i", data, p); p += 4
    if len(data) < p + 20:
        raise AnimError("the block is cut off")
    a.key_encoding, a.translation_format, a.rotation_format, a.scale_format = data[p:p + 4]; p += 4
    a.at["views"] = p
    bs_n, to_n, so_n, a.scale_strip = struct.unpack_from("<iiii", data, p); p += 16
    a.tail = data[p:]
    if a.key_encoding != AKF_PER_TRACK:
        raise AnimError("key encoding %d is not per-track" % a.key_encoding)
    if min(bs_n, to_n, so_n) < 0 or 4 * to_n + 4 * so_n + bs_n != nbytes:
        raise AnimError("buffer views do not add up")
    if to_n != 2 * len(a.track_map) or so_n not in (0, len(a.track_map)):
        raise AnimError("%d offsets for %d tracks" % (to_n, len(a.track_map)))
    if not 1 <= a.num_frames <= MAX_FRAMES:
        raise AnimError("frame count %d" % a.num_frames)
    a.track_offsets = list(struct.unpack_from("<%di" % to_n, buf, 0))
    a.scale_offsets = list(struct.unpack_from("<%di" % so_n, buf, 4 * to_n))
    a.stream = buf[4 * to_n + 4 * so_n:]
    a.has_scale = so_n > 0
    for off in a.track_offsets + a.scale_offsets:
        if off >= len(a.stream) or off < -1:
            raise AnimError("track offset %d outside the stream (%d bytes)" % (off, len(a.stream)))
    return a


def _prop_value_at(data, names, imps, exps, wanted):
    """Offset of the value of the tagged property `wanted` in the export data (an ObjectProperty's raw index)."""
    r = props.Reader(data, names, imps, exps)
    while True:
        t = r.tag()
        if t is None:
            raise AnimError("property %s not found" % wanted)
        if t["name"] == wanted:
            return r.p
        r.value(t["type"], t["size"], t)


# ---------------------------------------------------------------- removing tracks
def _shorten_map_property(head, names, imps, exps, keep, count):
    """head (export data up to the native part) with the tagged TrackToSkeletonMapTable (array of structs, one per track)
    cut to the tracks in keep; unchanged when the property is absent. Outer and inner tag sizes are written anew."""
    r = props.Reader(head, names, imps, exps)
    while True:
        start = r.p
        t = r.tag()
        if t is None:
            return head
        vstart = r.p
        if t["name"] == "TrackToSkeletonMapTable":
            break
        r.p = vstart + t["size"]
    if t["type"] != "ArrayProperty" or t.get("inner") != "StructProperty":
        raise AnimError("TrackToSkeletonMapTable in a form this module does not know")
    end = vstart + t["size"]
    if t["size"] < 4 or end > len(head):
        raise AnimError("TrackToSkeletonMapTable is cut off")
    n, = struct.unpack_from("<i", head, vstart)
    if n != count:
        raise AnimError("TrackToSkeletonMapTable has %d elements for %d tracks" % (n, count))
    r.p = istart = vstart + 4
    if r.tag() is None:
        raise AnimError("TrackToSkeletonMapTable: no struct tag")
    ihead = bytearray(head[istart:r.p])
    elems = []
    for _ in range(n):
        a = r.p
        r.props()
        elems.append(head[a:r.p])
    if r.p != end:
        raise AnimError("TrackToSkeletonMapTable does not end where its tag says")
    body = b"".join(e for i, e in enumerate(elems) if i in keep)
    struct.pack_into("<i", ihead, 16, len(body))
    value = struct.pack("<i", len(keep)) + bytes(ihead) + body
    outer = bytearray(head[start:vstart])
    struct.pack_into("<i", outer, 16, len(value))
    return head[:start] + bytes(outer) + value + head[end:]


def drop_tracks(ua, ue, drop):
    """(ua, ue) of the AnimSequence package without the tracks whose numbers are in drop, without re-encoding: the track
    table (CompressedTrackToSkeletonMapTable) and the track / scale offset arrays are shortened, the byte stream stays as
    it is (the keys of a dropped track remain in it unused), the counts are written anew and so is the tagged
    TrackToSkeletonMapTable when the sequence has one. Own code; the layout is the one _read describes. AnimError for a
    layout this module does not read or a track number outside the sequence. An empty drop returns the input bytes."""
    drop = set(drop)
    a = read(ua, ue)
    nt = len(a.track_map)
    if any(not isinstance(t, int) or not 0 <= t < nt for t in drop):
        raise AnimError("tracks %s are not in 0..%d" % (sorted(map(str, drop - set(range(nt)))), nt - 1))
    if not drop:
        return ua, ue
    try:
        return _drop(ua, ue, a, drop)
    except AnimError:
        raise
    except (struct.error, IndexError, ValueError, KeyError, TypeError) as e:
        raise AnimError("cannot rewrite the AnimSequence: %s" % e) from e


def _drop(ua, ue, a, drop):
    from uasset_pkg import Package
    names, imps, exps, ei = _export(ua, ue)
    nt = len(a.track_map)
    keep = [t for t in range(nt) if t not in drop]
    head = _shorten_map_property(a.head, names, imps, exps, set(keep), nt)
    offs = [a.track_offsets[2 * t + k] for t in keep for k in (0, 1)]
    soffs = [a.scale_offsets[t] for t in keep] if a.has_scale else []
    buf = struct.pack("<%di" % len(offs), *offs) + struct.pack("<%di" % len(soffs), *soffs) + a.stream
    _n, _c, soff, size = exps[ei][0], exps[ei][1], exps[ei][5], exps[ei][4]
    old = (ua + ue)[soff:soff + size]
    at, h = a.at, len(a.head)
    out = head + old[h:at["raw"]]                                        # guid, skeleton guid, strip flags, serialized
    out += struct.pack("<ii", a.raw_size, len(keep)) + struct.pack("<%di" % len(keep), *[a.track_map[t] for t in keep])
    out += old[at["curves"]:at["nbytes"]]                                # curve names as written
    out += struct.pack("<ii", len(buf), 0) + buf
    out += old[at["after_buf"]:at["views"]]                              # strings, curve bytes, frames, formats
    out += struct.pack("<iiii", len(a.stream), len(offs), len(soffs), a.scale_strip) + a.tail
    pk = Package.from_bytes(ua, ue)
    pk.exports[ei].data = out
    return pk.write()
