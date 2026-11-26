"""A cooked UE 4.27 USkeleton, read only: its reference skeleton, the translation retargeting mode of every bone and
which animation curves drive morph targets.

Export data (USkeleton::Serialize, Skeleton.cpp):
  tagged properties - BoneTree: array of BoneNode {TranslationRetargetingMode: EBoneTranslationRetargetingMode::<mode>}
  int32 bHasGuid (UObject; 0, else an FGuid follows)
  FReferenceSkeleton: TArray<FMeshBoneInfo {FName, int32 ParentIndex}>, TArray<FTransform> (10 floats: rotation xyzw,
      translation, scale), TMap<FName, int32> NameToIndex
  int32 NumOfRetargetSources, each FName + FReferencePose {FName PoseName, TArray<FTransform>}
  FGuid Guid
  FSmartNameContainer: TMap<FName, FSmartNameMapping>; a mapping (cooked, after SmartNameRefactorForDeterministicCooking)
      is TMap<FName, FCurveMetaData {bool bMaterial (4 bytes), bool bMorphtarget (4 bytes), TArray<FName> LinkedBones,
      uint8 MaxLOD}>; the mapping "AnimationCurves" holds the curves (SmartName.cpp, SmartName.h)
  (then the stripped marker names)
A curve whose meta data has bMorphtarget reaches the mesh's morph target of the same name (FAnimInstanceProxy::
UpdateCurvesToEvaluationContext); the others do not."""
import struct
import tkaread.converters  # noqa: F401
import uasset_props as up
from tkaread.formats import props as tagged

READER_VERSION = 1
MODES = ("Animation", "Skeleton", "AnimationScaled", "AnimationRelative", "OrientAndScale")   # EBoneTranslationRetargetingMode
CURVES = "AnimationCurves"                     # USkeleton::AnimCurveMappingName


class SkeletonError(ValueError):
    """The package is not a USkeleton this reader understands, or its data is damaged."""


class SkeletonAsset:
    """names, parents, poses ([10 floats] per bone, local to the parent), modes (per bone, one of MODES), curves ({name:
    {"material": bool, "morph_target": bool, "linked_bones": [names], "max_lod": int}}), morph_curves (the names whose
    curve drives a morph target), retarget_sources ({name: [10 floats] per bone})."""

    def __init__(self, names, parents, poses, modes, curves=None, retarget_sources=None):
        self.names, self.parents, self.poses, self.modes = list(names), list(parents), list(poses), list(modes)
        self.curves = dict(curves or {})
        self.morph_curves = {n for n, c in self.curves.items() if c.get("morph_target")}
        self.retarget_sources = dict(retarget_sources or {})

    def ref_poses(self, source="None"):
        """USkeleton::GetRefLocalPoses(RetargetSource): the named retarget source's pose, else the reference pose."""
        if source and source != "None" and source in self.retarget_sources:
            return self.retarget_sources[source]
        return self.poses


class _R:
    def __init__(self, data, p, names):
        self.d, self.p, self.names = data, p, names

    def i32(self):
        v = struct.unpack_from("<i", self.d, self.p)[0]; self.p += 4; return v

    def u32(self):
        v = struct.unpack_from("<I", self.d, self.p)[0]; self.p += 4; return v

    def count(self, limit=100000):
        n = self.i32()
        if not 0 <= n <= limit:
            raise SkeletonError("count %d at %d" % (n, self.p - 4))
        return n

    def fname(self):
        i, num = struct.unpack_from("<ii", self.d, self.p); self.p += 8
        if not 0 <= i < len(self.names):
            raise SkeletonError("name index %d at %d" % (i, self.p - 8))
        return self.names[i] + ("_%d" % (num - 1) if num else "")

    def transforms(self):
        n = self.count()
        out = [struct.unpack_from("<10f", self.d, self.p + 40 * k) for k in range(n)]
        self.p += 40 * n
        return out

    def u8(self):
        v = self.d[self.p]; self.p += 1; return v


def read(ua, ue):
    """The skeleton in a package (.uasset, .uexp bytes) -> SkeletonAsset; SkeletonError for anything else."""
    try:
        return _read(ua, ue)
    except SkeletonError:
        raise
    except (struct.error, IndexError, ValueError, KeyError, TypeError) as e:
        raise SkeletonError("unreadable Skeleton: %s" % e) from e


def _read(ua, ue):
    d, names, imps, exps, _th = up.read_summary_bytes(ua)
    hit = [e for e in exps if up.clsname(e[1], imps, exps) == "Skeleton"]
    if not hit:
        raise SkeletonError("no Skeleton export in the package")
    _name, _cls, _sup, _outer, size, soff = hit[0]
    allb = ua + ue
    if soff < 0 or size <= 0 or soff + size > len(allb):
        raise SkeletonError("the export reaches past the end of the package")
    data = allb[soff:soff + size]
    props, pr = tagged.read_props(data, names, imps, exps, SkeletonError)
    r = _R(data, pr.p, names)
    if r.i32():
        r.p += 16                                   # UObject's GUID
    n = r.count()
    bones = [(r.fname(), r.i32()) for _ in range(n)]
    poses = r.transforms()
    if len(poses) != n:
        raise SkeletonError("%d bones, %d poses" % (n, len(poses)))
    for _ in range(r.count()):                      # NameToIndexMap
        r.fname(); r.i32()
    sources = {}
    for _ in range(r.count()):
        key = r.fname()
        r.fname()                                   # FReferencePose.PoseName
        sources[key] = r.transforms()
    r.p += 16                                       # Guid
    curves = {}
    for _ in range(r.count()):
        mapping = r.fname()
        got = {}
        for _ in range(r.count()):
            cname = r.fname()
            mat, morph = r.u32(), r.u32()
            linked = [r.fname() for _ in range(r.count())]
            got[cname] = {"material": bool(mat), "morph_target": bool(morph), "linked_bones": linked, "max_lod": r.u8()}
        if mapping == CURVES:
            curves = got
    if r.p > len(data):
        raise SkeletonError("the export is cut off")
    tree = props.get("BoneTree") or []
    if not isinstance(tree, list) or len(tree) != n:
        raise SkeletonError("BoneTree has %s nodes for %d bones" % (len(tree) if isinstance(tree, list) else "no", n))
    modes = []
    for node in tree:
        m = (node or {}).get("TranslationRetargetingMode", "Animation") if isinstance(node, dict) else None
        m = str(m).split("::")[-1] if m is not None else None
        if m not in MODES:
            raise SkeletonError("retargeting mode %r" % m)
        modes.append(m)
    return SkeletonAsset([b[0] for b in bones], [b[1] for b in bones], poses, modes, curves, sources)
