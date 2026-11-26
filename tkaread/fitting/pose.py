"""Jodi's pose, made as the game makes it while she stands:

* Jodi_Anim turns foot_* and ball_* (ModifyBone, rotation additive in bone space, alpha HeelBlend) and applies the
  additive sequence Female_Feet at time Feet Additive (a scale of four leaf bones under the feet);
* Jodi_Anim applies Female_Morph_Breasts and Female_Morph_Waist (scale of Breast_L/R and Morph_Waist) with the save
  game's Boobs Size (less Get Boobs Morph For Animation's factor x the strongest MorphWeight of worn Breast-type
  pieces: fitting.bodystate) and Waist;
* Character_Player_Base lifts the mesh by the heel's Thickness (Set Heel Height -> Set Mesh Height);
* clothes follow the body bone of the same name (SetMasterPoseComponent).

Everything here is in UE mesh space (cm, Z up); (x, -y, z) / 100 is a right-handed space in metres. Matrices are 3 rows of 4
(rotation and scale, translation in the last column) as nested lists. Plain Python: the skeletons have ~100 bones."""
import math

# What of Jodi_Anim and Jodi's class this takes is read from the install (fitting.gamevalues):
# the floor's height in mesh space ("floor_z"), the foot nodes' turns ("foot_yaw": ModifyBone, rotation
# additive in bone space, alpha HeelBlend; Rotation (pitch 0, yaw, roll 0) as the asset stores it in UE space), the scale
# deltas of Female_Feet ("feet_scale": additive, linearly from 0 at its first frame to the delta at its last; Jodi_Anim
# plays it at ExplicitTime Feet Additive, no loop, so clamped), Female_Morph_Breasts and Female_Morph_Waist
# ("breast_scale", "waist_scale", applied with Boobs Size and Waist).
# Without them the neutral values: no turn, no additive.
ZERO_ANIMWEIGHT_THRESH = 0.00001    # UE: below this a skeletal control is not evaluated


class Heel:
    """What Clothes_Comp gives the player: Set Heel Height(HeelHeight, Thickness) and Feet Additive = MorphWeight."""

    def __init__(self, height_ratio=0.0, thickness=0.0, feet_additive=0.0):
        self.height_ratio, self.thickness, self.feet_additive = float(height_ratio), float(thickness), float(feet_additive)

    @property
    def lift(self):
        """cm the mesh (and with it every piece of clothing) rises: Set Mesh Height puts it Thickness above its rest."""
        return self.thickness

    def __eq__(self, other):
        return isinstance(other, Heel) and self.key() == other.key()

    def key(self):
        return (self.height_ratio, self.thickness, self.feet_additive)

    def __repr__(self):
        return "Heel(%g, %g, %g)" % self.key()


def heel_blend(height_ratio, ignore_heel_blend=0.0):
    """Jodi_Anim: HeelBlend = (1 - curve "Ignore Heel Blend") * (1 - Heels Height Ratio); the curve is 0 while she
    stands. The skeletal control clamps its alpha to 0..1 (FAnimNode_SkeletalControlBase::Update_AnyThread)."""
    return min(1.0, max(0.0, (1.0 - ignore_heel_blend) * (1.0 - height_ratio)))


# ---- quaternions (x, y, z, w) as UE's FQuat: a * b turns by b first, then by a

def q_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)


def q_normal(q):
    n = math.sqrt(sum(c * c for c in q))
    return tuple(c / n for c in q) if n > 1e-12 else (0.0, 0.0, 0.0, 1.0)


def q_rotate(q, v):
    x, y, z, w = q
    tx, ty, tz = 2 * (y * v[2] - z * v[1]), 2 * (z * v[0] - x * v[2]), 2 * (x * v[1] - y * v[0])
    return (v[0] + w * tx + y * tz - z * ty, v[1] + w * ty + z * tx - x * tz, v[2] + w * tz + x * ty - y * tx)


def yaw_quat(deg):
    """FRotator(0, yaw, 0).Quaternion()."""
    h = math.radians(deg) / 2
    return (0.0, 0.0, math.sin(h), math.cos(h))


def fast_lerp(a, b, alpha):
    """FQuat::FastLerp then normalized: what blending two local poses does to the rotation."""
    bias = 1.0 if sum(x * y for x, y in zip(a, b)) >= 0 else -1.0
    return q_normal(tuple(bv * alpha + av * bias * (1 - alpha) for av, bv in zip(a, b)))


# ---- transforms (FTransform: rotation, translation, scale) and 3x4 matrices

def matrix(rot, trans, scale):
    """FTransform::ToMatrixWithScale."""
    x, y, z, w = q_normal(rot)
    r = ((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
         (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
         (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)))
    return [[r[i][0] * scale[0], r[i][1] * scale[1], r[i][2] * scale[2], trans[i]] for i in range(3)]


def mat_mul(a, b):
    """a * b for 3x4 affine matrices (b first, then a)."""
    return [[sum(a[i][k] * b[k][j] for k in range(3)) + (a[i][3] if j == 3 else 0.0) for j in range(4)] for i in range(3)]


def mat_inverse(m):
    a, b, c = m[0][:3], m[1][:3], m[2][:3]
    det = a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0])
    if abs(det) < 1e-12:
        return [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]]
    inv = [[(b[1] * c[2] - b[2] * c[1]) / det, (a[2] * c[1] - a[1] * c[2]) / det, (a[1] * b[2] - a[2] * b[1]) / det],
           [(b[2] * c[0] - b[0] * c[2]) / det, (a[0] * c[2] - a[2] * c[0]) / det, (a[2] * b[0] - a[0] * b[2]) / det],
           [(b[0] * c[1] - b[1] * c[0]) / det, (a[1] * c[0] - a[0] * c[1]) / det, (a[0] * b[1] - a[1] * b[0]) / det]]
    t = [m[0][3], m[1][3], m[2][3]]
    return [inv[i] + [-sum(inv[i][k] * t[k] for k in range(3))] for i in range(3)]


IDENTITY = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]]


def compose(local, parent):
    """FTransform local * parent (local first): the component-space transform of a child bone."""
    (lr, lt, ls), (pr, pt, ps) = local, parent
    t = q_rotate(pr, (ps[0] * lt[0], ps[1] * lt[1], ps[2] * lt[2]))
    return (q_mul(pr, lr), (t[0] + pt[0], t[1] + pt[1], t[2] + pt[2]), (ls[0] * ps[0], ls[1] * ps[1], ls[2] * ps[2]))


class Skeleton:
    """A mesh's reference skeleton: bones [(name, parent)] with parents before children, poses [10 floats] (rotation
    xyzw, translation, scale; local to the parent) as skelmesh.Mesh has them."""

    def __init__(self, bones, poses):
        self.names = [b[0] for b in bones]
        self.parents = [int(b[1]) for b in bones]
        self.local = [(tuple(p[0:4]), tuple(p[4:7]), tuple(p[7:10])) for p in poses]
        self.index = {}
        for i, n in enumerate(self.names):
            self.index.setdefault(str(n).lower(), i)          # FNames compare without case
        self._bind = None
        self._bind_inv = None

    def find(self, name):
        return self.index.get(str(name).lower())

    def bind(self):
        """Component-space reference pose as the engine composes it for the inverse bind matrices
        (USkeletalMesh::CalculateInvRefMatrices: products of the local ref pose matrices)."""
        if self._bind is None:
            out = []
            for i, (r, t, s) in enumerate(self.local):
                m = matrix(r, t, s)
                p = self.parents[i]
                out.append(mat_mul(out[p], m) if 0 <= p < i else m)
            self._bind = out
        return self._bind

    def bind_inverse(self):
        if self._bind_inv is None:
            self._bind_inv = [mat_inverse(m) for m in self.bind()]
        return self._bind_inv


def additive_alpha(alpha):
    """(engine) FAnimNode_ApplyAdditive::Update_AnyThread with AlphaInputType Float: ActualAlpha =
    AlphaScaleBias.ApplyTo(AlphaScaleBiasClamp.ApplyTo(Alpha)); Jodi_Anim's nodes have the defaults (no map range, no
    clamp, no interpolation; Scale 1, Bias 0), and FInputScaleBias::ApplyTo clamps to 0..1."""
    return min(1.0, max(0.0, float(alpha or 0.0)))


def _apply_scale(skel, local, table, k):
    """The scale part of an additive pose at weight k: local * (1 + k * delta) per bone (AccumulateWithAdditiveScale,
    BlendFromIdentityAndAccumulate)."""
    for name, delta in table:
        i = skel.find(name)
        if i is None:
            continue
        r, t, s = local[i]
        local[i] = (r, t, tuple(s[a] * (1 + k * delta[a]) for a in range(3)))


def _scale_additive(skel, local, table, alpha):
    """(engine) FAnimNode_ApplyAdditive: only alpha > ZERO_ANIMWEIGHT_THRESH (FAnimWeight::IsRelevant) is applied, and
    always in local space (AnimNode_ApplyAdditive.cpp:82: AccumulateAdditivePose(..., AAT_LocalSpaceBase)), whatever
    additive type the sequence has; the rotation and translation parts of these sequences are identity."""
    alpha = additive_alpha(alpha)
    if alpha > ZERO_ANIMWEIGHT_THRESH:
        _apply_scale(skel, local, table, alpha)


def posed_locals(skel, heel, alphas=None, base=None, values=None):
    """The body's local transforms after Jodi_Anim's chain: the foot nodes, ApplyAdditive Female_Morph_Breasts (alpha
    alphas["boobs"]), Female_Morph_Waist (alphas["waist"]), Female_Feet. base: a local pose to start from instead of the
    reference pose; values: fitting.gamevalues' (None: the neutral ones)."""
    from tkaread.fitting import gamevalues
    local = list(base) if base is not None else list(skel.local)
    alpha = heel_blend(heel.height_ratio)
    if alpha >= ZERO_ANIMWEIGHT_THRESH:
        for name, deg in gamevalues.get(values, "foot_yaw"):
            i = skel.find(name)
            if i is None:
                continue
            r, t, s = local[i]
            target = q_mul(r, yaw_quat(deg))
            local[i] = (target if alpha >= 1 - ZERO_ANIMWEIGHT_THRESH else fast_lerp(r, target, alpha), t, s)
    alphas = alphas or {}
    _scale_additive(skel, local, gamevalues.get(values, "breast_scale"), alphas.get("boobs", 0.0))
    _scale_additive(skel, local, gamevalues.get(values, "waist_scale"), alphas.get("waist", 0.0))
    k = min(1.0, max(0.0, heel.feet_additive))      # Female_Feet at ExplicitTime k (clamped), its node's alpha 1
    if k > 0:
        _apply_scale(skel, local, gamevalues.get(values, "feet_scale"), k)
    return local


def body_component(skel, heel, alphas=None, base=None, values=None):
    """Component-space matrices of the posed body (FCSPose: local * parent, as FTransforms)."""
    cs = []
    for i, tr in enumerate(posed_locals(skel, heel, alphas, base, values)):
        p = skel.parents[i]
        cs.append(compose(tr, cs[p]) if 0 <= p < i else tr)
    return [matrix(*t) for t in cs]


def body_matrices(skel, heel, alphas=None, base=None, values=None):
    """Skinning matrices of the body: posed component space times the inverse bind pose."""
    return [mat_mul(m, inv) for m, inv in zip(body_component(skel, heel, alphas, base, values), skel.bind_inverse())]


def clothes_matrices(skel, body, heel, body_cs=None, values=None):
    """Skinning matrices of a piece on the body (SetMasterPoseComponent; UpdateRefToLocalMatrices): a bone with a body
    bone of the same name takes that bone's component-space matrix; any other follows its parent with its own local ref
    pose. Without a body the piece keeps its bind pose. body_cs: body_component(body, heel), when already made (else made
    with values, fitting.gamevalues')."""
    if body is None:
        return [[row[:] for row in IDENTITY] for _ in skel.names]
    body_cs = body_cs or body_component(body, heel, values=values)
    comp = []
    for i, name in enumerate(skel.names):
        j = body.find(name)
        if j is not None:
            comp.append(body_cs[j])
        else:
            m = matrix(*skel.local[i])
            p = skel.parents[i]
            comp.append(mat_mul(comp[p], m) if 0 <= p < i else m)
    return [mat_mul(m, inv) for m, inv in zip(comp, skel.bind_inverse())]


def skin_point(mats, bones, weights, v):
    """A vertex skinned on the CPU as the GPU does it (weights in 1/255, not renormalized): for checks and tests."""
    out = [0.0, 0.0, 0.0]
    for b, w in zip(bones, weights):
        if w:
            m = mats[b]
            for r in range(3):
                out[r] += w / 255.0 * (m[r][0] * v[0] + m[r][1] * v[1] + m[r][2] * v[2] + m[r][3])
    return out
