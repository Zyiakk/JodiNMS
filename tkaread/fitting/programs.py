"""The body's material programs: which materials are drawn with their
material's own base pass shaders, generated at run time from the player's install (the skin,
the eye, the eyelashes, the hair, the mouth, Shader_Unlit, the mouth overlay and the scalp's
lit translucent ShaderPrincipled), the textures and static switches describe names for them, and the values of the
engine and of assets the glue needs. No material formula is kept here."""

EXACT = {"skin", "eye", "eyelashes", "unlit", "mouth_overlay", "hair", "principled"}
# the textures each program's material reads (by parameter name; eye's EyeNormals and MidPlaneDisplacement are no
# parameters, material.REFERENCED); they are bound by the map's uniform set (by_key)
TEXTURES = {"skin": ("MainTex", "ScarsTex", "NormalTex"),
            "eye": ("NormalMap", "ScleraColor", "IrisTex", "EmissiveTex", "HDR"),
            "eyelashes": ("MainTex",),
            "unlit": ("MainTex",),
            "mouth_overlay": (),
            # Unique_Hair_Value only bends the hair tangent (lighting); Noise is ReferencedTextures[0] (material.REFERENCED)
            "hair": ("Root", "Depth", "Alpha", "Unique_Hair_Value"),
            "principled": ("MainTex", "MetallicTex", "NormalTex")}
# texture inputs that are TextureCubes (M_EyeRefractive's HDR: t11, sampled with the reflection vector)
CUBES = {"eye": ("HDR",)}
# the mouth overlay's shaders read the frame's SceneTextures.ScreenSpaceAOTexture through the TranslucentBasePass buffer
# its resource table names, computed as the engine computes it. Where no pass fills it the engine binds WhiteDefault2D
# (SceneRenderTargets.cpp, engine): SCENE_AO is that texel's value.
SCENE_AO = 1.0
# the static switches describe names (ShaderPrincipled's, the skin's); the maps bake them into the shaders that
# run (the hair's SubtractTipFromDepth too), so nothing here reads them
SWITCHES = {"skin": ("UseMakeup", "UseScarsTex"), "principled": ("UseMetallicTex", "UseNormalTex")}
# a switch describe names gets the value the chosen map was compiled with: the chain's StaticParameters; a
# switch no link sets has the base Material's default, which the cooked package does not keep (editor-only
# StaticSwitchValues, engine MaterialCachedData.h:182) - the map shows it where the switch samples a texture: that
# texture is in the map's uniform set or not. A switch without such a texture is off.
SWITCH_TEXTURES = {"skin": {"UseMakeup": "MakeupTex", "UseScarsTex": "ScarsTex"},
                   "principled": {"UseMetallicTex": "MetallicTex", "UseNormalTex": "NormalTex"}}
# the textures a program's map samples that are no parameters, in the map's buffer order (the uniform set's textures without
# a name, "#0", "#1", ...; material.describe resolves each through ReferencedTextures at its TextureIndex)
UNNAMED = {"eye": ("EyeNormals", "MidPlaneDisplacement"), "hair": ("Noise",)}


def switches(program, given, textures=()):
    """The program's static switches (SWITCHES) as its map has them: the given value (the chain's), else whether the
    texture the switch samples is in the map's uniform set (SWITCH_TEXTURES; textures: its texture names), else off."""
    ev, names = SWITCH_TEXTURES.get(program, {}), {t for t in textures if t}
    return {n: bool(given[n]) if n in given else (ev.get(n) in names) for n in SWITCHES.get(program, ())}


def assumed(program, given, textures=()):
    """The switches switches() reads as off without any reason: no link sets them and the map shows nothing of them
    (no texture of SWITCH_TEXTURES for them). Reported (switch_assumed)."""
    ev = SWITCH_TEXTURES.get(program, {})
    return [n for n in SWITCHES.get(program, ()) if n not in given and n not in ev]


def exact(program, shaders):
    """True when the program's material has its map in the player's game with the base pass shaders generated
    (shaders: store.material_shaders' MaterialShaders; None or a ShaderUnavailable: not)."""
    return program in EXACT and shaders is not None and hasattr(shaders, "uniforms") and hasattr(shaders, "map_hash")
