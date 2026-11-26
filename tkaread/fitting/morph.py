"""Morph target weights applied before skinning, in bind space: p += w * dp and TangentZ += w * dTangentZ (normalized,
TangentX re-orthonormalized, in the vertex shader). The sum of all morphs of a part is made here once per weight change
and uploaded as two vertex attributes.

Checked against the game's compiled shaders: the game takes the GPU path
(r.MorphTarget.Mode 1); GPUMorphNormalizeCS divides the summed dTangentZ by the accumulated weight W only when W > 1,
W being one morph's signed weight for any vertex (the update shader indexes the weight buffer by delta, not by vertex).
With weights up to 1, as the game sets them, no division happens, which is what sums() does; W > 1 is not reproduced.
A morph is active at |w| > ACTIVE_WEIGHT, as the engine's AppendActiveMorphTargets makes it; this engine build has no
r.MorphTarget.Min/MaxBlendWeight, so no weight is clamped."""
import array, struct

RECORD = 28
# SetMorphTarget(Name, Value, bRemoveZeroWeight = true), as every call in the game makes it, removes the name from the
# component's MorphTargetCurves when |Value| <= this (game exe, USkeletalMeshComponent::SetMorphTarget): such a weight is
# no entry, so on a piece it does not replace the body's.
REMOVE_WEIGHT = 1e-5
# FAnimationRuntime::AppendActiveMorphTargets: active at |w| > MinMorphTargetBlendWeight, SMALL_NUMBER ((engine)
# Runtime/Engine/Private/SkeletalRender.cpp:18, Animation/AnimationRuntime.cpp:2126-2195); no upper limit
ACTIVE_WEIGHT = 1e-8


def effective(weights):
    """The morphs a weight makes active, as the engine: |w| > ACTIVE_WEIGHT, the weight as given (no clamp)."""
    out = {}
    for name, w in (weights or {}).items():
        w = float(w)
        if abs(w) > ACTIVE_WEIGHT:
            out[name] = w
    return out


def sums(vertices, data, index, weights):
    w = effective(weights)
    used = [(w[name], first, count) for name, first, count in index or [] if name in w]
    if not used:
        return None
    dp, dn = array.array("f", [0.0]) * (3 * vertices), array.array("f", [0.0]) * (3 * vertices)
    touched = False
    for weight, first, count in used:
        for x, y, z, nx, ny, nz, v in struct.iter_unpack("<6fI", data[first * RECORD:(first + count) * RECORD]):
            if v >= vertices:
                continue
            o = 3 * v
            dp[o] += weight * x; dp[o + 1] += weight * y; dp[o + 2] += weight * z
            dn[o] += weight * nx; dn[o + 1] += weight * ny; dn[o + 2] += weight * nz
            touched = True
    return (dp.tobytes(), dn.tobytes()) if touched else None
