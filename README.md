# JodiNMS

Jodi from *The Killing Antidote* (TKA), dressed in one of your AltUI looks, as the player character of *No Man's Sky*
(NMS). This package is the process and its scripts: it reads a look from your TKA install, fits it onto the NMS
skeleton and builds a mod folder for NMS.

![Jodi standing in front of her ship on a red asteroid in No Man's Sky](versions/0.1.0/screenshots/01-jodi-and-her-ship.jpg)

| ![Leaving the ship and walking up to the camera](versions/0.1.0/screenshots/landing.gif) | ![Taking off with the jetpack and landing again](versions/0.1.0/screenshots/jetpack.gif) | ![Running to the ship and boarding it](versions/0.1.0/screenshots/boarding-the-ship.gif) |
|---|---|---|

**It contains no assets.** No mesh, no texture, no file of either game (the pictures here are screenshots and
short clips of the game with a built mod). Everything is read from your own installs
when you run it. The only binary files are the Oodle
decoder of tkaread (GPL-3, its source is in tkaread/native/src) and its synthetic self-test archive. What it builds
does contain assets, see [Assets](#assets) at the end.

## What you get

- Jodi replaces the NMS character in third person: your look's body (body mod and AltUI's body sliders), skin with
  make-up, face, hair and clothes, with her own proportions in every animation.
- NPCs and everything else in the game stay as they are.
- One command line tool, `jodinms.py`, that runs the steps, checks its own results and installs with a backup.

| ![On a pink planet, seen from the front](versions/0.1.0/screenshots/02-on-a-pink-planet.jpg) | ![Walking to the ship](versions/0.1.0/screenshots/06-walking-to-the-ship.jpg) |
|---|---|
| ![Jetpack](versions/0.1.0/screenshots/03-jetpack.jpg) | ![In flight](versions/0.1.0/screenshots/04-in-flight.jpg) |

![From the side, on an asteroid](versions/0.1.0/screenshots/05-side-view.jpg)

## Status

| | |
|---|---|
| Played in the game | One look, on NMS build `6AECADFD-0781A000` (Steam). Reported fine: movement and animations, teleport and reload (the case that used to break), NPCs unchanged. Played again on build `6B06F3B5-0781F000`, for which the mod builds file for file the same: standing, walking and running, jetpack, multitool, an emote, teleport, reload and NPCs reported fine. |
| Rebuilt for the check | The same look, from a fresh extraction and a fresh export with the scripts as they are here, gives all 527 files byte-identical to the played mod. |
| Built but not played | Two more looks run through every step and pass the checks: one on a high-poly body mod with three hair meshes, one on the game's own body, barefoot, with half of its pieces missing from the install. Their previews look right; nobody has seen them in the game. |
| Windows | Nothing has run on Windows itself yet; everything above ran on Linux, the game through Proton. Checked with Windows Python 3.12 under Wine: the requirements install; `doctor`, `looks` and the whole look export (the reader library with `tkaoodle.dll`) give the same meshes, textures and material data as on Linux; so do the pak reader, the skeleton script and the stream check. Not tried there: Blender, MBINCompiler.exe and with it the rest of `nms` and `mod`. Expect small fixes on the first real run. |
| Tools used | Python 3.14, Blender 5.3, MBINCompiler v7.14.0-pre1. |

## What you need

| | |
|---|---|
| No Man's Sky | The Steam PC version. On the install this was made with no setting was needed: the game loaded the mod folder as soon as it existed. |
| The Killing Antidote | Installed, with AltUI and at least one saved look. Every mod the look uses must be installed. |
| Python 3.12 or newer | With the packages of `requirements.txt`. (Made with 3.14. 3.12 was checked with Windows Python under Wine for `doctor`, `looks` and the look export.) |
| Blender 5.0 or newer | Runs in the background, no add-ons needed. |
| MBINCompiler | The release that belongs to your NMS version (github.com/monkeyman192/MBINCompiler). The `nms` step tests that it fits. |
| Disk space | About 0.5 GB per look, plus 0.2 to 0.3 GB for every backup of an installed mod. |

## Set up

1. Unpack this package into a short path (on Windows the build writes long file names; `C:\JodiNMS` is safer
   than a deep folder). Create a Python environment and install the packages:

       python -m venv build/venv
       build\venv\Scripts\python -m pip install -r requirements.txt        (Linux: build/venv/bin/python)

   From here on `python` in the commands stands for this environment's Python: `build\venv\Scripts\python` on
   Windows (with backslashes, the Windows command prompt does not take `/` there), `build/venv/bin/python` on
   Linux. Every command is that Python, then `jodinms.py`, then the step.

2. Copy `config.example.toml` to `config.toml` (next to it) and enter your paths, Windows paths with forward
   slashes as the file says.

3. Check:

       python jodinms.py doctor

   Every line must say `ok`. A `NOTE` on the NMS build means your game is newer than the one this was played with;
   the later steps then tell you whether its files still have the layout the scripts expect.

## Run it

    python jodinms.py looks                 # the names of your looks
    python jodinms.py all "Look 52"         # nms, look, fit, mod  (about 10 minutes, half of it the animations)
    python jodinms.py preview "Look 52"     # optional: pictures of the fitted figure in animation frames
    python jodinms.py install "Look 52"     # with the game closed

`all` runs these steps; each can be run alone, and each writes a log next to its output:

| Step | Reads | Writes (below `build/`) | Checks itself |
|---|---|---|---|
| `nms` | the game's `.pak` archives | `nms/`: 11 files of the player character, 8 of them as MXML, `skeleton.json`, `info.json` | MBINCompiler writes four of the files back byte-identical; the game build is recorded |
| `look "<name>"` | `AltUI_Looks.sav` (a copy), your TKA install through tkaread | `looks/<name>/tka/`: `parts/*.npz`, `tex/*.png`, `materials.json`, `look.blend`, `preview_*.png` | lists pieces it cannot find and settings it does not apply as `NOTE` |
| `fit "<name>"` | `look.blend`, `nms/skeleton.json` | `looks/<name>/fit/`: `jodi_prop.blend`, `skeleton_jodi.json` | reports bones that miss their target (`FIT off`) |
| `mod "<name>"` | all of the above, the game's animations | `looks/<name>/mod/JodiNMS/`, `mod/manifest.json` | bone matrices against the game's, round trips of every converted file, stream layout of both geometries |
| `preview "<name>"` | the fit, three animations of the game | `looks/<name>/preview/*.png` | — |
| `install "<name>"` | the built mod | `GAMEDATA/MODS/JodiNMS` in the game, `backup/<time>/` | refuses while the game runs or after a game update; compares the copy with the build |
| `uninstall` | | moves the installed mod to `backup/<time>/` | refuses while the game runs |
| `status` | | | which build is installed, for which game build |

The games are only read. The only place written outside `build/` is `GAMEDATA/MODS/JodiNMS`, and only by `install`
and `uninstall`.

## Look before you start the game

A play test costs time. These checks cost none:

1. **`looks/<name>/tka/preview_front.png`, `preview_face.png`**: is this the look as TKA shows it? Wrong colours,
   a grey piece or an open mouth show here already. Every `TEX NOTE` line of the `look` step names a material the
   export does not understand.
2. **`python jodinms.py preview "<name>"`**: `rest_*.png` shows the NMS bones as red dots, they must sit in her
   joints. The other pictures show her in frames of the game's idle, run and wave animations. Skin through clothes,
   torn shoulders or a bent back show here. These pictures are untextured, so hair made of cards looks like
   sheets; what the mod does not draw is left out.
3. **The last lines of `mod`**: `CHECK ok` twice. A `CHECK ERROR` means the build would draw thin wedges in the game;
   do not install it.

In the game, look at: standing, walking, running, jetpack, the multitool drawn, an emote; then teleport or reload a
save and look at hands, head and feet again (the one fault that only showed after a reload is the one `CHECK`
guards); then an NPC in a station or base, who must look as always.

## Install, remove, update

- `install` copies the mod to `<game>/GAMEDATA/MODS/JodiNMS` and keeps what was there in `build/backup/<time>/`.
  On its next start the game lists the folder in `<game>/Binaries/SETTINGS/GCMODSETTINGS.MXML`.
- The game loads **every** folder below `GAMEDATA/MODS`. Renaming the folder does not switch the mod off; use
  `uninstall`, which moves it out.
- To go back to an earlier build: `uninstall`, then copy the folder from `build/backup/<time>/JodiNMS` back.

**After a game update** the installed mod overrides new game files with old copies of them (player scene, geometry,
descriptor, entity, animations). New equipment or animations can then be missing; a crash is possible. So:

    python jodinms.py uninstall
    python jodinms.py nms              # notices the new build and extracts again
    python jodinms.py fit "<name>"     # the skeleton may have changed
    python jodinms.py mod "<name>"
    python jodinms.py install "<name>"

`fit`, `mod` and `install` refuse to work with files of another game build, so this cannot be forgotten. Get the
MBINCompiler release for the new game version first. If a step stops with an assertion, the game's files have
changed in a way the scripts do not expect; `docs/how-it-works.md` says what each of them relies on.

## Other looks

General, the same for every look: the NMS side (sub-scene, hiding, bones, animations, checks), the fit, the atlas
building, the body and its sliders, clothes rows from any installed mod, hair, make-up, face.

Tuned on few looks, so expect work here:

- **Materials** (`scripts/tka_textures.py`). TKA's own shaders (`ShaderSkin`, `ShaderClothes`, `M_Hair_Master`, the
  eye) are reproduced. For any other shader the script takes what tkaread's `describe` finds, often just a
  base texture. A plain material without parameters gets the base colour and normal map its graph references
  (picked by format and name, so check them); one that references nothing gets a default colour. Both are
  reported as `TEX NOTE`. A few special cases are in the code (parameter names in Chinese, "black" and "metal" by
  the shader's name, latex).
- **Her height** follows from her shoes, because her soles must reach the ground: about 1.95 m in high heels,
  about 2.09 m barefoot.
- **Hair brightness**: `[tune] hair_gain` in the config, calibrated on one hairstyle.
- **Jetpack flames** start where the backpack chosen in No Man's Sky has its nozzles, about hip height behind
  her. For a look with a backpack of its own, `[tune] jets` in the config puts them at its nozzles.
- **Skin under clothes** is removed where clothes lie within 3 cm (`COVER` in `scripts/export_mesh.py`). Loose
  clothes far from the body leave the skin, tight ones can still show it in strong poses.

## Known limits

- The NMS character's own equipment is hidden for good: helmet, backpack, cape, armour. You can still choose it
  in the appearance editor, it just is not drawn. The editor's body shape slider no longer does anything.
- First person view and multiplayer were not looked at.
- Nothing moves on its own: no cloth or hair physics, no blinking, the look's expression is fixed. Bones of TKA
  that NMS has no partner for (physics, twist, face) follow their nearest mapped parent.
- Not drawn: translucent materials (an overlay for eye shadow and the mouth on the body; on clothes, anything
  see-through like veils or glass), cloth simulation helpers.
- Eyes are baked without refraction.
- Not applied from the look, and reported when present: per-slot material overrides, oil, mutation, body sliders
  newer than tkaread's copy of AltUI's list (leg spacing).
- A piece whose mod is not installed is left out, with a `NOTE`.
- The bounds the game culls the figure with come from the NMS character (about ±0.7 m wide, 2.2 m high). A look
  that reaches far beyond that (wings, a train) can vanish while only the overhang is on screen;
  `scripts/build_part.py` says what to add then.
- The mod is about 200 MB: 73 MB textures, 64 MB animations (they have to be separate copies, see how-it-works),
  53 MB for the player's stream file (only to hide its meshes).
- An `ANIM ERROR` line in the `mod` step means MBINCompiler did not write that animation back correctly; it then
  stays the game's original, and Jodi moves with NMS bone lengths while it plays.

## Files

    jodinms.py              the tool: steps, checks, install
    config.example.toml     paths (copy to config.toml)
    requirements.txt        Python packages
    README.md               this file
    CHANGELOG.md            what changed between versions
    docs/how-it-works.md    what the mod consists of and why; what the scripts rely on in the game's files
    scripts/                one script per step; each says at its top what it reads, writes and assumes
    tkaread/                the reader library for The Killing Antidote (paks, meshes, textures, look logic). Its
                            Python files are MIT; it includes a small native Oodle decoder (tkaoodle, GPL-3, with
                            its source and that of the oozextract crate it is built on): see tkaread/LICENSES.md.
    LICENSE                 MIT for the scripts and documents; the package as a whole goes under the GPL-3

## Assets

This package holds none. What you build with it does:

- `build/looks/<name>/` holds meshes and textures of TKA and of the mods your look wears.
- The mod folder holds those, converted, and changed copies of NMS files.

Both are for your own use on your own machine. Do not pass them on or upload them.
