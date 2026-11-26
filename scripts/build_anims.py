"""Jodi's own animation set: the player character gets the animations converted to Jodi's bone lengths under a path
of its own, every other figure keeps the originals.

  python -I scripts/build_anims.py <mod folder>

Environment: ANIM_MOD (output of anim_lengths.py), POSE_MXML (pose_anim.py), ENTITY_SRC (the original
playercharacter.entity.mbin), ANIMDATA_SRC (the original character.animcomponent.data.mbin), MBINCOMPILER.

Why: the animations below `models/common/player/playercharacter/anims/` and the body shape pose do not belong to the
player character alone. All NPC entities (Gek, Korvax, Vy'keen, travellers, Autophage, holograms ...) point at the
same ~500 files and the same pose. With Jodi's versions at the original paths every NPC walked with Jodi's bone
lengths (narrower hips and shoulders, shorter fingers) and without body shape steps. So:

- Jodi's animations and pose lie below `.../playercharacter/janim/...` (the same subfolders; `JANIM` is as long as
  `ANIMS`, so the paths keep their length).
- `playercharacter.entity.mbin`: the paths of the animation component and of the pose point there. In the original
  the component is linked to `anims/character.animcomponent.data` and also holds that file's content embedded
  (byte-identical, for the player and the NPCs). Which of the two the game reads is not known, so both are changed:
  the embedded paths, and the link, which now goes to our own copy `janim/character.animcomponent.data` with the
  same changed paths.
- Only what was converted is redirected; everything else stays with the original.
- The base pose `playercharacter.anim.mbin` belongs to the player scene alone and stays at its place. The player
  scene attaches only this one entity, so there is no player character with the original animations.

The files are patched in place (strings of equal length). Cross-check: the same change through MXML and MBINCompiler
gives byte-identical files.
"""
import os
import re
import shutil
import subprocess
import sys

MOD = sys.argv[1]
ANIM_MOD = os.environ['ANIM_MOD']
REL = 'models/common/player/playercharacter'
HEAD = b'MODELS/COMMON/PLAYER'
OLD, NEW = b'/PLAYERCHARACTER/ANIMS/', b'/PLAYERCHARACTER/JANIM/'
PATH = re.compile(rb'MODELS/COMMON/PLAYER/PLAYERCHARACTER/ANIMS/([A-Z0-9_/]+\.ANIM\.MBIN)\0')
LINK_OLD = b'models/common/player/playercharacter/anims/character.animcomponent.data.mxml\0'
LINK_NEW = b'models/common/player/playercharacter/janim/character.animcomponent.data.mxml\0'
POSE = 'PLAYERCHARACTER_POSE.ANIM.MBIN'


def redirect(buf, have):
    """Move the paths of the animations in `have` from ANIMS to JANIM; returns (redirected, left alone)."""
    done, kept = set(), set()
    for m in PATH.finditer(bytes(buf)):
        rel = m.group(1).decode()
        if rel not in have:
            kept.add(rel)
            continue
        a = m.start() + len(HEAD)
        assert buf[a:a + len(OLD)] == OLD
        buf[a:a + len(OLD)] = NEW
        done.add(rel)
    return done, kept


def main():
    src = os.path.join(ANIM_MOD, REL, 'anims')
    have = {os.path.relpath(os.path.join(d, f), src).replace(os.sep, '/').upper()
            for d, _, fs in os.walk(src) for f in fs if f.endswith('.anim.mbin')}
    have.add(POSE)

    entity = bytearray(open(os.environ['ENTITY_SRC'], 'rb').read())
    done, kept = redirect(entity, have)
    assert POSE in done, 'the path of the pose was not found in the entity'
    assert entity.count(LINK_OLD) == 1, 'the link of the animation component was not found (exactly once)'
    entity = entity.replace(LINK_OLD, LINK_NEW)
    animdata = bytearray(open(os.environ['ANIMDATA_SRC'], 'rb').read())
    done_d, kept_d = redirect(animdata, have)
    assert done_d == done - {POSE} and kept_d == kept, 'entity and character.animcomponent.data name different animations'

    out = os.path.join(MOD, REL)
    janim = os.path.join(out, 'janim')
    os.makedirs(os.path.join(out, 'playercharacter', 'entities'), exist_ok=True)
    os.makedirs(janim, exist_ok=True)
    open(os.path.join(out, 'playercharacter', 'entities', 'playercharacter.entity.mbin'), 'wb').write(entity)
    open(os.path.join(janim, 'character.animcomponent.data.mbin'), 'wb').write(animdata)
    for rel in sorted(done - {POSE}):
        dst = os.path.join(janim, rel.lower())
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy(os.path.join(src, rel.lower()), dst)
    # convert the body shape pose (pose_anim.py)
    tmp = os.path.join(MOD, '..', 'anim_tmp')
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    pose = os.path.join(tmp, os.path.basename(os.environ['POSE_MXML']))
    shutil.copy(os.environ['POSE_MXML'], pose)
    subprocess.run([os.environ['MBINCOMPILER'], 'convert', '-y', '-q', '-f', '-d', tmp, pose], check=True)
    shutil.copy(pose.replace('.MXML', '.MBIN'), os.path.join(janim, POSE.lower()))
    shutil.rmtree(tmp)
    # the base pose of the player scene stays at its place
    shutil.copy(os.path.join(ANIM_MOD, REL, 'playercharacter.anim.mbin'), os.path.join(out, 'playercharacter.anim.mbin'))

    # self check: every redirected target is in the mod, the shared original paths stay untouched
    missing = [r for r in done if not os.path.isfile(os.path.join(janim, r.lower()))]
    assert not missing, f'redirected but not in the mod: {missing[:5]}'
    assert not os.path.exists(os.path.join(out, 'anims')), 'the mod must not replace the shared animations (anims/)'
    print(f'ANIM own set: {len(done) - 1} animations + pose in {REL}/janim, entity and animation list redirected')
    if kept:
        print(f'ANIM left with the original (not converted): {sorted(kept)}')


main()
