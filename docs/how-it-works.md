# How it works

What the mod consists of, why each part is there, and what the scripts rely on in the files of the two games. Read
this when a step stops after a game update, or before changing a script.

How each fact was found is marked: **(game)** seen in the running game, **(files)** read from or compared across
the game's files, **(code)** read in the game's code, **(guess)** assumed and so far not contradicted.
All of it refers to NMS build `6AECADFD-0781A000`.

## The chain

    AltUI_Looks.sav ──gvas_props──▶ the look (names, sliders, colours)
    TKA install ──tka_look, tka_textures (tkaread)──▶ posed meshes, textures, materials
        ──tka_look_blend──▶ look.blend
    NMS paks ──hgpak, MBINCompiler, scene_tree, nms_skeleton──▶ player files, skeleton.json
    look.blend + skeleton.json ──fit_jodi──▶ jodi_prop.blend, skeleton_jodi.json (NMS skeleton, her bone lengths)
        ──export_mesh──▶ mesh in NMS axes ──build_textures──▶ atlases, materials, mesh with atlas UVs
        ──build_part──▶ Jodi's sub-scene
    player files + skeleton_jodi.json ──build_mod──▶ player character: hidden, her bones, reference to the sub-scene
    game animations + skeleton_jodi.json ──anim_lengths, pose_anim, build_anims──▶ her own animation set
    ──check_streams──▶ mod folder

## The mod folder

    models/common/player/playercharacter/
      playercharacter.scene.mbin            the player scene: every mesh hidden, joints on her rest pose, reference JodiPart
      playercharacter.geometry.mbin.pc      bind matrices and local rest pose of the 68 core bones on her
      playercharacter.geometry.data.mbin.pc the player's streams, first triangle of every mesh degenerate (hides it)
      playercharacter.descriptor.mbin       the sub-scene's path added to what the game loads
      playercharacter.anim.mbin             base pose with her bone lengths
      playercharacter/entities/playercharacter.entity.mbin   animation paths redirected to janim/
      janim/...                             503 animations and the body shape pose with her bone lengths
      janim/character.animcomponent.data.mbin                the animation list, redirected likewise
      parts/jodi/jodi.scene.mbin            her sub-scene: a copy of the skeleton, the group _Jodi_Main, her meshes
      parts/jodi/jodi.geometry.mbin.pc      \ her geometry
      parts/jodi/jodi.geometry.data.mbin.pc /
      parts/jodi/jodi.descriptor.mbin       the choice that makes _Jodi_Main visible
      jodi/haut|kleid|haar.material.mbin    three materials: skin, clothes, hair
    textures/jodi/<group>.base.dds, .base.masks.dds, .base.normal.dds

Loose files below `GAMEDATA/MODS/<folder>/` take the place of the game's files of the same path **(game)**.

## The player character as the game ships it

- One scene, `playercharacter.scene.mbin`, with the skeleton and 850 meshes: every helmet, torso, backpack and
  glove of every race. One geometry file (`.geometry.mbin.pc`: layouts, bind data, per-mesh ranges) and one stream
  file (`.geometry.data.mbin.pc`: the vertex data) **(files)**.
- Which meshes show is chosen through *descriptors*: named choices, stored in the save game, resolved against
  `playercharacter.descriptor.mbin`. A reference, locator or instanced model whose name starts with `_` is kept
  only if a descriptor chooses it; a name without a leading `_` is always kept **(code)**.
- Equipment that is a scene of its own ("part", e.g. `parts/head/headatlas.scene.mbin`) is attached through a
  REFERENCE node in the player scene and loaded only if its path stands in the `ReferencePaths` of an active
  descriptor **(game: without the entry the sub-scene never appeared)**.
- A part scene carries a copy of the player's skeleton with the same `JOINTHASH`, and is drawn with the player's
  animated skeleton, not one of its own **(files, code)**.

## Jodi as a sub-scene (`build_part.py`)

Her meshes do not replace meshes of the character; she is one more part. That keeps her independent of what the
save game wears. The template is `headatlas` (scene, geometry, descriptor). What the game needs before it draws a
part, each found by a test that failed without it **(game)**:

1. The REFERENCE node in the player scene. Ours is a copy of the `_Head_Atlas` reference, renamed `JodiPart`: no
   leading `_`, so no descriptor switches it off.
2. The scene's path in `ReferencePaths` of `_PLAYER_MAIN`, the one descriptor that is always active.
3. Inside the part, the meshes below a group (`_Jodi_Main`) and a descriptor file of the part's own that chooses
   it: type `_JODI_`, one choice `_JODI_MAIN`, which is also the first entry of `ProcGenNodeNames` in the geometry.
   53 of the game's 54 part scenes have such a file **(files)**.
4. Hashes as the game computes them: `NameHash` of nodes and `HASH` of meshes are Jenkins one-at-a-time over the
   upper-case name **(files: checked on headatlas)**. Copied or CRC values keep the part invisible.
5. A consistent geometry header: `VertexCount` / `IndexCount` are the sums over the meshes; each mesh has its own
   consecutive vertex range (`MeshVertRStart/End` in the geometry, `VERTRSTARTPHYSI` / `VERTRENDPHYSICS` in the
   scene) and index start (`BATCHSTARTPHYSI`); bound hulls are the 8 corners of each mesh's box.

### The stream rule (`check_streams.py`)

In all 12 534 geometry files of the game the three streams of a mesh lie directly behind each other: vertex
stream, indices, position stream, with no alignment between them **(files)**. If the position stream starts later,
the game loses that many bytes at its end when it loads the model a second time (teleport, reload): the last vertex
of the mesh gets wrong z and w, and a thin wedge shoots out of the figure **(game)**. MBINCompiler lays the
streams out its own way, so `build_part.py` converts placeholders and appends the real streams itself
(`nmsgeo.DataFile.append_mesh`). `check_streams.py` tests the rule on everything in the mod.

### Vertex data (`nmsgeo.py`)

- Player character: vertex stream of 20 bytes (colour u8×4, joints u8×4, weights half×4, tangent frame u32),
  position stream of 16 bytes (position half×4, UV half×4), indices u16 **(files)**.
- Parts: the same without the colour, 16 bytes **(files)**.
- Joint indices are local to the mesh: they index a slice of `SkinMatrixLayout` that starts at `FIRSTSKINMAT`.
  The player's meshes use at most 30 joints each, so we split by body region into pieces of at most 30 joints; a
  piece with more vertices than 16-bit indices can address is cut further (the head of a high-poly body).
- Tangent frame (`mkTangentFrame`): the normal octahedral in 10 + 10 bits, the tangent as one 8-bit component
  with sign and selector bits in a basis derived from the normal, one bit for the bitangent's sign **(decoded from
  the game's shaders, checked against game meshes)**.
- `JointExtents` are left as the template has them. The game builds one moving box for the whole figure from the
  extents of the player's geometry and of all attached parts, and uses it for every mesh **(code)**. The player's
  geometry keeps its original extents, which cover Jodi.

## Hiding the game's character (`build_mod.py`)

Per entry of the player's stream file the first three indices are set to 0, and every MESH node gets
`BATCHCOUNT` 3: one degenerate triangle each. Entries are taken from the stream file, not matched by name: two
meshes share a name and hash **(files)**. The geometry MBIN is patched in place because MBINCompiler reorders it;
the scene and the descriptor go through MXML and come back byte-identical apart from the changes.

### Jetpack flames (`[tune] jets`)

The flames do not hang on the jet joints of the skeleton. The game starts them at the scene's LOCATOR nodes whose
names begin with `JETFX_L`, `JETFX_R` or `JETFX_M` (the prefixes are listed in
`metadata/gamestate/playerdata/thrustercustomisationdata.mbin`); each backpack group of the player scene has its
own, at the nozzles of that backpack. Moving the joint `player01_jets_AuxSHJnt` in the scene, the bind matrices
and all animations left the flames where they were; moving the locators moved them **(game)**.

With `jets = [side, back, height]` (cm, in Jodi's own space as she stands in the look: on the floor, `back`
behind her middle) `build_mod.py` sets all ten locators of the player scene to that place, so it does not depend
on the backpack chosen in the game. Rotation and scale of the locators stay: the flames point down and about 19
degrees backwards, and the "cape" backpack keeps its small flames. Backpacks that are scenes of their own keep
their places. The fit writes `fit.json` (scale and shift from the look to the fitted figure) for the conversion.

## Bones

The fit does not stretch Jodi onto the game's proportions (the NMS figure has a short trunk and wide shoulders);
it makes a copy of the NMS skeleton with her bone lengths, `skeleton_jodi.json`, and writes those lengths
everywhere the game keeps them:

| Where | What | Script |
|---|---|---|
| every animation of the player | local offsets of the bones | `anim_lengths.py` |
| `playercharacter_pose.anim.mbin` | the body shape pose: offsets in all frames, frames 361–400 frozen to 360 | `pose_anim.py` |
| `playercharacter.anim.mbin` | the base pose (2 frames) | `anim_lengths.py` |
| `JointBindings` of both geometries | `InvBindMatrix`, and `BindRotate` / `BindScale` / `BindTranslate`, local to the parent | `build_mod.py`, `build_part.py` |
| JOINT nodes of both scenes | `TransX/Y/Z`, the local rest offset | `nmsgeo.set_scene_joints` |

The game takes the lengths it animates with from the animations **(game: with only the pose changed she kept NMS
hips and shoulders)**. The other places are kept consistent with them.

`JointBindings`: list header at file offset `0xA0` of the geometry MBIN, 104 bytes per joint: the inverse bind
matrix as 16 floats column by column, rotation (x y z w) at +64, scale at +80, translation at +92 **(files)**.
`build_mod.py` asserts that the matrices it replaces are the inverses of the extracted skeleton.

MBINCompiler mis-encodes some rotations of animations (which ones depends on the frame, not the value). Both
animation scripts convert, read back and compare; `pose_anim.py` repairs, `anim_lengths.py` drops a file that
fails (it then stays the game's).

## Her own animation set (`build_anims.py`)

The animations below `playercharacter/anims/` and the body shape pose are shared: the entities of the NPC races
point at the same files **(files)**. With her versions at those paths every NPC had her proportions. So her copies
go to `playercharacter/janim/` and `playercharacter.entity.mbin` is redirected. The entity links to
`anims/character.animcomponent.data` and also embeds that file's content; which one the game reads is not known,
so the embedded paths are changed and the link points to a redirected copy in `janim/` **(game: works; which of the
two does it is not separated)**. `JANIM` has the length of `ANIMS`, so the strings are patched in place.

## Materials and textures (`build_textures.py`)

- Three materials from one template, `buiinnertorso.material.mbin` (the game's uber shader), each with three
  textures: `gDiffuseMap` (BC7 with a DX10 header), `gMasksMap` (BC5; R roughness, G metallic **(guess, looks
  right)**), `gNormalMap` (BC5, X and Y).
- `MaterialClass` values on the player character: Opaque, OpaqueBeforeUI, Cutout, DoubleSided, Translucent,
  Additive, Glow, GlowTranslucent. Only combinations the game uses itself are built: clothes `DoubleSided` with
  the flag `_F36_DOUBLESIDED` (the flag occurs with that class only), hair `Cutout` without it. Cutout is
  one-sided, so every hair triangle is added a second time, reversed.
- The alpha test of `Cutout` also needs two bits (4 and 16) in the y of the uniform `gDynamicFlags`: every Cutout
  material of the game has y = 21 or 53, the opaque ones 0 or 33 (the template has 33). With the class alone the
  game draws eyelashes and hair cards as whole faces. **(Read off the game's materials, not off the shader; seen in
  the game with one look.)**
- One atlas per material: each TKA material becomes a tile (at most 2048 px for skin and hair, 1024 px for
  clothes; a plain colour becomes 32 px), UVs are moved into the tile with a 4 px margin.
- TKA's hair shader brightens the hair far beyond its texture; the diffuse colour is raised to match
  (`HAIR_GAIN`).

## From TKA to Blender (`tka_look.py`, `tka_textures.py`, `tka_look_blend.py`)

The look names rows and values; what the game makes of them is rebuilt with the reader library tkaread:

- **Pieces**: each worn row from the clothes table mixed in last (mods after the game).
- **Pose**: the game's standing pose with the heel of the shoe worn, then AltUI's body scales (the body mod's
  `Body_Scale` table times the look's sliders), clothes and hair following the body's bones of the same name.
- **Morphs** before skinning: breast and waist values, the face as AltUI's face tab applies it (expressions scaled
  to a sum of 1, the virtual `Mouth_Close`).
- **Skin**: the look's skin texture with the make-up drawn in as the game's render target does it, then AltUI's
  coloured rows over it.
- **Body mask**: body triangles the worn clothes mask out are removed (as the skin shader discards them).
- **Colours**: per piece and per slot as the look stores them.
- **Materials**: TKA's own shaders by their parameters. A plain material without parameters (many mods build
  theirs that way) gets the textures its graph references: the normal map is known by its format, the base colour
  by its name. Materials that draw nothing (helpers of the cloth simulation, hair helper faces) are marked `hidden`.

`look.blend` holds an armature `jodi` and one mesh `Jodi` with a material `<part>#<slot>` per material slot.
`materials.json` marks each material as `body`, `cloth` or `hair` and names the skin; later steps go by that.

## The fit (`fit_jodi.py`)

- Axes: NMS has Y up and the face towards −Z; Blender (x, y, z) = NMS (−x, z, y), a rotation. The NMS bones named
  `l_` lie at +X, which is the figure's right side; bones are mapped by position, not by name.
- Jodi is scaled so that her pelvis is as high above her soles as the NMS pelvis is above the ground; the
  animations put the pelvis there, so this is what keeps her feet on the floor. Her height in NMS follows from it
  and from her shoes: about 1.95 m in 9.5 cm heels, about 2.09 m barefoot (the top head joint of the NMS figure
  is at 1.96 m).
- `skeleton_jodi.json`: for every mapped bone the direction of the NMS offset is kept and its length becomes
  hers. Hips, balls of the feet, spine, neck, head and collar bones take her real offset instead (`REAL_DIR`):
  with NMS directions there she stood stooped and on tiptoe.
- Weights move to the NMS bone names, at most four per vertex; bones without a partner give their weight to the
  nearest mapped ancestor.

## The mesh (`export_mesh.py`)

- Corners with the same vertex and UV and normals within rounding noise become one vertex; real edges stay split.
- A side of a piece that is turned inside out in TKA is flipped (found by comparing it with its mirror image).
- Skin under clothes is dropped where clothes lie within 3 cm along the normal at four points of the triangle.

## What to look at after a game update

The scripts stop with a message or an assertion when one of these no longer holds:

- the 11 files of `GAME_FILES` in `jodinms.py` exist in the game's archives;
- MBINCompiler reads them and writes scene and descriptor files back byte-identical;
- the scene's node layout (`scene_tree.py`: header 0x20, nodes of 0x80 bytes);
- `JointBindings` at 0xA0 with 104-byte entries, `StreamMetaDataArray` at 0x160 with 0x38-byte entries, stream
  file entries of 0x48 bytes;
- the nodes `_Head_Atlas` (REFERENCE) and the descriptor `_PLAYER_MAIN` exist;
- the pose animation has its body shape frames at 360–400;
- the entity holds the animation paths as upper-case strings below `MODELS/COMMON/PLAYER/PLAYERCHARACTER/ANIMS/`
  and the link `.../anims/character.animcomponent.data.mxml` exactly once.

A change the scripts cannot see (a new field with a meaning, a different stream rule) shows only in the game. Then
compare with a part of the game: `headatlas` is the model for everything `build_part.py` writes.

## Faults met on the way, and where their causes are

None of these shows in the builds that were played. The table is kept for whoever changes the scripts or meets
one of them with another look or a later game version.

| You see | Cause | Where |
|---|---|---|
| A thin dark wedge or line from a hand, the head or a foot, often only after teleport or reload | padding in front of a mesh's position stream | `CHECK` at the end of `mod`; `nmsgeo.DataFile.append_mesh` |
| No figure at all, only the jetpack flame | the sub-scene is not loaded or its group not chosen | `build_mod.py` (reference, `ReferencePaths`), `build_part.py` (descriptor, hashes) |
| Long arms, short trunk, wide hips | she runs on NMS bone lengths: animations not converted or not redirected | step 5 of `mod`, `build_anims.py` |
| She stands rigid | the redirected animation paths lead nowhere | `build_anims.py`, the `janim` folder in the mod |
| NPCs with her proportions | her animations lie at the game's own paths | must not happen: `build_anims.py` asserts it |
| Stooped, head in front of the body | spine and neck pulled onto the straight NMS spine | `REAL_DIR` in `fit_jodi.py` |
| A shoe or glove dark or see-through from outside | the piece is turned inside out in TKA, which draws clothes two-sided | the flip in `export_mesh.py` (`EXPORT flipped`) |
| Skin through clothes when she moves | skin under the piece was kept | `COVER` in `export_mesh.py` |
| Hair too dark or too bright | TKA's hair shading is brighter than its texture | `[tune] hair_gain` |
| Jetpack flames beside the look's own backpack | they start at the game's backpack nozzles | `[tune] jets` |
| Mouth open | expressions add up | `face_weights` in `tka_look.py` |
| A piece plain grey | its material is not understood | `TEX NOTE`, `tka_textures.py` |
