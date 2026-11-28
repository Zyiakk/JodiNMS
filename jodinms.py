#!/usr/bin/env python3
"""JodiNMS: an AltUI look of Jodi (The Killing Antidote) as the player character of No Man's Sky.

  python jodinms.py doctor                 check paths, tools and versions
  python jodinms.py looks                  list the looks in AltUI_Looks.sav
  python jodinms.py nms [--force]          extract the player character's files from the game (read only)
  python jodinms.py look "<look>"          TKA -> meshes, textures, look.blend
  python jodinms.py fit "<look>"           Blender: Jodi onto the NMS skeleton, with her own proportions
  python jodinms.py mod "<look>"           build the mod folder and check it
  python jodinms.py all "<look>"           nms, look, fit and mod in one go
  python jodinms.py preview "<look>"       optional: render the fitted figure in frames of NMS animations
  python jodinms.py status                 what is built, what is installed
  python jodinms.py install "<look>"       back up the installed mod, then copy the new one (refuses while NMS runs)
  python jodinms.py uninstall              move the installed mod out of the game into the backup folder

Paths come from config.toml next to this file (template: config.example.toml), or --config <file>.
Everything is written below the build folder; the games are only read. Only install / uninstall touch the NMS folder,
and only GAMEDATA/MODS/JodiNMS. The whole process is described in README.md.
"""
import argparse
import datetime
import glob
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(ROOT, 'scripts')
MOD_NAME = 'JodiNMS'
PC = 'models/common/player/playercharacter'
# game path of Jodi's sub-scene, as build_part.py writes it
SUB_SCENE = 'MODELS\\COMMON\\PLAYER\\PLAYERCHARACTER\\PARTS\\JODI\\JODI.SCENE.MBIN'
# NMS.exe builds (TimeDateStamp-SizeOfImage) the process has been played with
VALIDATED_BUILDS = ('6AECADFD-0781A000',)

# What the build reads from the game (paths inside the paks). `mxml`: also converted with MBINCompiler.
GAME_FILES = [
    (f'{PC}/playercharacter.scene.mbin', True),
    (f'{PC}/playercharacter.geometry.mbin.pc', True),
    (f'{PC}/playercharacter.geometry.data.mbin.pc', False),
    (f'{PC}/playercharacter.descriptor.mbin', True),
    (f'{PC}/playercharacter/entities/playercharacter.entity.mbin', False),
    (f'{PC}/playercharacter/buiinnertorso.material.mbin', True),      # an uber shader material, the template for ours
    (f'{PC}/anims/character.animcomponent.data.mbin', False),
    (f'{PC}/anims/playercharacter_pose.anim.mbin', True),             # the body shape pose
    (f'{PC}/parts/head/headatlas.scene.mbin', True),                  # a part scene of the game, the pattern for Jodi's
    (f'{PC}/parts/head/headatlas.geometry.mbin.pc', True),
    (f'{PC}/parts/head/headatlas.descriptor.mbin', True),
]
# files MBINCompiler has to write back byte for byte (after the 0x20 byte header): the test that it fits the game
ROUND_TRIP = ['playercharacter.scene', 'playercharacter.descriptor', 'headatlas.scene', 'headatlas.descriptor']
# animations for `preview`: (path below anims/, frames)
PREVIEW_ANIMS = [('interaction/idles/0h_idle_basic_01', '0'), ('locomotion/0h_loco/0h_run_fwd', '0,6'),
                 ('emotes/0h_emote_greet_wave', '30')]


class Fail(Exception):
    """A step cannot go on; the message says what to do."""


# --- configuration ------------------------------------------------------------------------------------------------

class Config:
    def __init__(self, path):
        import tomllib
        if not os.path.isfile(path):
            raise Fail(f'no configuration: {path}\n  copy config.example.toml to config.toml and enter your paths')
        with open(path, 'rb') as f:
            try:
                raw = tomllib.load(f)
            except tomllib.TOMLDecodeError as e:
                raise Fail(f'{path} cannot be read: {e}\n  write Windows paths with forward slashes in double '
                           f'quotes ("C:/Games/No Man\'s Sky"); a single \\ inside double quotes is an error') from None
        self.file = os.path.abspath(path)
        base = os.path.dirname(self.file)

        def value(section, key, default=None):
            v = raw.get(section, {}).get(key, default)
            return os.path.expanduser(os.path.expandvars(str(v))) if v not in (None, '') else None

        def folder(section, key, default=None):
            v = value(section, key, default)
            return os.path.normpath(os.path.join(base, v)) if v else None

        def program(section, key, default=None):
            """A path (relative to the config file) or the name of a program on PATH."""
            v = value(section, key, default)
            if not v:
                return None
            if os.path.isabs(v) or os.sep in v or '/' in v or os.path.exists(os.path.join(base, v)):
                return os.path.normpath(os.path.join(base, v))
            return shutil.which(v) or v

        self.nms = folder('nms', 'game_dir')
        self.mbc = program('nms', 'mbincompiler')
        self.blender = program('tools', 'blender', 'blender')
        self.tka_game = folder('tka', 'game_dir')
        self.looks_sav = folder('tka', 'looks_sav')
        self.build = folder('build', 'dir', 'build')
        self.hair_gain = raw.get('tune', {}).get('hair_gain')
        self.jets = raw.get('tune', {}).get('jets')
        if self.jets is not None and not (isinstance(self.jets, list) and len(self.jets) == 3
                                          and all(isinstance(v, (int, float)) for v in self.jets)):
            raise Fail('[tune] jets must be three numbers: [side, back, height] in cm')
        self.nms_dir = os.path.join(self.build, 'nms')

    def look_dir(self, name):
        slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
        if not slug:
            raise Fail(f'look name {name!r} gives no folder name')
        return os.path.join(self.build, 'looks', slug)

    def mods_dir(self):
        return os.path.join(self.nms, 'GAMEDATA', 'MODS')


# --- running things -----------------------------------------------------------------------------------------------

def say(text=''):
    print(text, flush=True)


def run(cmd, log=None, show=None, env=None):
    """Run a program. Its whole output goes to `log`; lines starting with one of `show` (all lines if None) are
    printed. Raises Fail with the end of the output when the program fails."""
    full = dict(os.environ)
    full.update(env or {})
    tail = []
    out = open(log, 'a', encoding='utf-8') if log else None
    try:
        if out:
            out.write('\n$ ' + ' '.join(cmd) + '\n')
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=full, text=True,
                                 encoding='utf-8', errors='replace')
        except OSError as e:
            raise Fail(f'cannot start {cmd[0]}: {e}')
        for line in p.stdout:
            line = line.rstrip('\r\n')
            if out:
                out.write(line + '\n')
            tail = (tail + [line])[-25:]
            if show is None or line.startswith(show):
                say('  ' + line[:200])
        if p.wait():
            raise Fail(f'{os.path.basename(cmd[0])} failed (exit code {p.returncode})'
                       + (f', full output in {log}' if log else '') + ':\n    ' + '\n    '.join(tail))
    finally:
        if out:
            out.close()


def py(name, *args):
    """A script of ours in the Python that runs this file, isolated from the environment, UTF-8 output."""
    return [sys.executable, '-I', '-X', 'utf8', os.path.join(SCRIPTS, name), *map(str, args)]


def tka_py(cfg, name, *args):
    """(command, environment) of a script that imports the bundled reader library (tkaread)."""
    if not os.path.isfile(os.path.join(ROOT, 'tkaread', '__init__.py')):
        raise Fail('the folder "tkaread" is missing next to jodinms.py: unpack the package again')
    env = {'PYTHONPATH': os.pathsep.join(x for x in (ROOT, os.environ.get('PYTHONPATH')) if x)}
    if cfg.tka_game:
        env['TKA_GAME_DIR'] = cfg.tka_game
    return [sys.executable, '-X', 'utf8', os.path.join(SCRIPTS, name), *map(str, args)], env


def blender(cfg, name, *args, blend=None):
    """Blender in the background with factory settings (no add-ons, no user preferences); a failing script fails
    the run."""
    cmd = [cfg.blender, '-b', '--factory-startup']
    if blend:
        cmd.append(blend)
    return cmd + ['--python-exit-code', '1', '--python', os.path.join(SCRIPTS, name), '--', *map(str, args)]


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def tree_hashes(folder):
    """{relative path with /: sha256} of every file below a folder."""
    out = {}
    for d, _, files in os.walk(folder):
        for f in files:
            p = os.path.join(d, f)
            out[os.path.relpath(p, folder).replace(os.sep, '/')] = sha256(p)
    return out


def need(path, hint):
    if not os.path.exists(path):
        raise Fail(f'missing: {path}\n  {hint}')
    return path


# --- No Man's Sky -------------------------------------------------------------------------------------------------

def nms_exe(cfg):
    return os.path.join(cfg.nms or '', 'Binaries', 'NMS.exe')


def nms_build_id(cfg):
    """<TimeDateStamp>-<SizeOfImage> of NMS.exe: changes with every game update."""
    with open(need(nms_exe(cfg), '[nms] game_dir must be the folder that contains Binaries and GAMEDATA'), 'rb') as f:
        head = f.read(4096)
    pe = struct.unpack_from('<I', head, 0x3C)[0]
    return '%08X-%08X' % (struct.unpack_from('<I', head, pe + 8)[0], struct.unpack_from('<I', head, pe + 24 + 56)[0])


def nms_running():
    """True when the game runs (Windows: task list; Linux: a process started with a path ending in NMS.exe)."""
    if os.name == 'nt':
        r = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq NMS.exe', '/NH'], capture_output=True, text=True)
        return 'nms.exe' in r.stdout.lower()
    for pid in os.listdir('/proc'):
        if not pid.isdigit() or int(pid) == os.getpid():
            continue
        try:
            with open(f'/proc/{pid}/cmdline', 'rb') as f:
                args = f.read().split(b'\0')
        except OSError:
            continue
        if any(a.replace(b'\\', b'/').rsplit(b'/', 1)[-1].lower() == b'nms.exe' for a in args):
            return True
    return False


class Paks:
    """The game's HGPAK archives; a file is looked up in all of them (which archive holds it may change with updates)."""
    FIRST = ('AnimMBIN', 'MeshCommon', 'EntitySceneMBIN', 'Precache', 'MetadataEtc')

    def __init__(self, cfg):
        sys.path.insert(0, SCRIPTS)
        try:
            import hgpak
        except ImportError as e:
            raise Fail(f'{e}: install the packages of requirements.txt into the Python that runs jodinms.py')
        self.hgpak = hgpak
        folder = os.path.join(cfg.nms, 'GAMEDATA', 'PCBANKS')
        files = sorted(glob.glob(os.path.join(glob.escape(folder), 'NMSARC.*.pak')))
        if not files:
            raise Fail(f'no NMSARC.*.pak in {folder}')
        rank = {f'NMSARC.{n}.pak': i for i, n in enumerate(self.FIRST)}
        self.files = sorted(files, key=lambda f: (rank.get(os.path.basename(f), len(rank)), f))
        self.opened = {}

    def find(self, rel):
        key = hashlib.md5(rel.lower().encode()).digest()
        for f in self.files:
            if f not in self.opened:
                self.opened[f] = self.hgpak.Pak(f)
            if key in self.opened[f].files:
                return f
        raise Fail(f'not in any game archive: {rel}\n  the game has changed: this file is part of what the build expects')

    def read(self, rel):
        return self.opened[self.find(rel)].read(rel)


def mbc_convert(cfg, path, out_dir, log=None):
    """MBIN <-> MXML with MBINCompiler, one file per call (several files in one call gave no output)."""
    run([cfg.mbc, 'convert', '-y', '-q', '-f', '-d', out_dir, path], log, show=())


def mxml_name(rel):
    """The name MBINCompiler gives the MXML of a game file: x.scene.mbin -> x.scene.MXML, x.geometry.mbin.pc ->
    x.geometry.MXML."""
    base = os.path.basename(rel)
    if base.endswith('.pc'):
        base = base[:-3]
    return base[:-len('.mbin')] + '.MXML'


def nms_info(cfg):
    p = os.path.join(cfg.nms_dir, 'info.json')
    return json.load(open(p)) if os.path.isfile(p) else None


def require_nms(cfg):
    """The extracted game files, checked against the installed game."""
    info = nms_info(cfg)
    if not info:
        raise Fail('the game files are not extracted yet: run  python jodinms.py nms')
    now = nms_build_id(cfg)
    if info['game_build'] != now:
        raise Fail(f'the game was updated (build {info["game_build"]} -> {now}) since its files were extracted.\n'
                   '  run  python jodinms.py nms  and then fit and mod again; see "After a game update" in README.md')
    return info


def stage_nms(cfg, force=False):
    need(cfg.nms or '', '[nms] game_dir is not set')
    need(cfg.mbc or '', '[nms] mbincompiler is not set or does not exist')
    build = nms_build_id(cfg)
    info = nms_info(cfg)
    out = cfg.nms_dir
    if info and info['game_build'] == build and not force:
        say(f'nms: files of game build {build} are already extracted ({out})')
        return
    say(f'nms: extracting the player character from game build {build}')
    if build not in VALIDATED_BUILDS:
        say(f'  NOTE: this build has not been played with the mod yet (validated: {", ".join(VALIDATED_BUILDS)}).')
        say('  The checks of this step and of `mod` decide whether the files still have the expected layout.')
    for name in ('game', 'mxml'):                           # only what this step writes
        shutil.rmtree(os.path.join(out, name), ignore_errors=True)
    for name in ('info.json', 'scene.json', 'skeleton.json'):
        if os.path.exists(os.path.join(out, name)):
            os.remove(os.path.join(out, name))
    os.makedirs(os.path.join(out, 'mxml'), exist_ok=True)
    log = os.path.join(out, 'nms.log')
    if os.path.exists(log):
        os.remove(log)
    paks = Paks(cfg)
    where = {}
    for rel, to_mxml in GAME_FILES:
        dst = os.path.join(out, 'game', *rel.split('/'))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        where[rel] = os.path.basename(paks.find(rel))
        with open(dst, 'wb') as f:
            f.write(paks.read(rel))
        if to_mxml:
            mbc_convert(cfg, dst, os.path.join(out, 'mxml'), log)
            need(os.path.join(out, 'mxml', mxml_name(rel)), f'MBINCompiler did not convert {rel}: wrong version for '
                 'this game build? (see the log)')
    say(f'  {len(GAME_FILES)} files extracted, {sum(m for _, m in GAME_FILES)} converted to MXML')
    version = subprocess.run([cfg.mbc, 'version'], capture_output=True, text=True).stdout.strip().splitlines()
    # MBINCompiler must fit the game build: what it reads it has to write back unchanged
    bad = []
    with tempfile.TemporaryDirectory(prefix='roundtrip-', dir=out) as tmp:
        for rel, _ in GAME_FILES:
            stem = mxml_name(rel)[:-len('.MXML')]
            if stem not in ROUND_TRIP:
                continue
            shutil.copy(os.path.join(out, 'mxml', stem + '.MXML'), tmp)
            mbc_convert(cfg, os.path.join(tmp, stem + '.MXML'), tmp, log)
            back = open(os.path.join(tmp, stem + '.MBIN'), 'rb').read()
            orig = open(os.path.join(out, 'game', *rel.split('/')), 'rb').read()
            if back[0x20:] != orig[0x20:]:
                bad.append(stem)
    if bad:
        raise Fail('MBINCompiler does not write these game files back unchanged: ' + ', '.join(bad)
                   + '\n  use the MBINCompiler release that belongs to your game version')
    say(f'  round trip through {version[0] if version else "MBINCompiler"}: {len(ROUND_TRIP)} files byte-identical')
    run(py('scene_tree.py', os.path.join(out, 'game', *PC.split('/'), 'playercharacter.scene.mbin'),
           os.path.join(out, 'scene.json')), log)
    run(py('nms_skeleton.py', out), log)
    json.dump({'game_build': build, 'mbincompiler': version[0] if version else None,
               'anim_pak': where[f'{PC}/anims/playercharacter_pose.anim.mbin'], 'paks': where,
               'extracted': datetime.datetime.now().isoformat(timespec='seconds')},
              open(os.path.join(out, 'info.json'), 'w'), indent=1)
    say(f'  written to {out}')


# --- The Killing Antidote -----------------------------------------------------------------------------------------

def tka_env(cfg):
    """What the reader library reports about itself and the game (scripts/tka_env.py)."""
    cmd, env = tka_py(cfg, 'tka_env.py')
    full = dict(os.environ)
    full.update(env)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', env=full)
    except OSError as e:
        raise Fail(f'cannot start {cmd[0]}: {e}')
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Fail('the reader library does not start:\n' + (r.stderr or r.stdout)[-1500:])


def looks_sav(cfg):
    if cfg.looks_sav:
        return need(cfg.looks_sav, '[tka] looks_sav does not exist')
    info = tka_env(cfg)
    if info.get('error'):
        raise Fail('the reader library is not usable: ' + info['error'] + '\n  run  python jodinms.py doctor')
    if not info.get('saves'):
        raise Fail('the game\'s save folder was not found: set [tka] looks_sav to your AltUI_Looks.sav')
    return need(os.path.join(info['saves'], 'AltUI_Looks.sav'), 'no AltUI looks saved yet? Else set [tka] looks_sav')


def read_looks(cfg):
    """The looks of AltUI_Looks.sav, read from a copy (never the file the game may be writing)."""
    sys.path.insert(0, SCRIPTS)
    import gvas_props
    src = looks_sav(cfg)
    os.makedirs(cfg.build, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='looks-', suffix='.sav', dir=cfg.build)
    os.close(fd)
    try:
        shutil.copyfile(src, tmp)
        saved = gvas_props.read(tmp)
        return saved.get('Looks') or saved.get('looks') or []
    finally:
        os.remove(tmp)


def stage_looks(cfg):
    for lk in read_looks(cfg):
        snap = lk.get('Snap') or {}
        body = snap.get('Body') if snap.get('Body') not in (None, '', 'None') else '(the game\'s)'
        say(f"{lk.get('Name')!s:28s} body {body:26s} hair {snap.get('Hair')!s:24s} "
            f"{len(snap.get('Worn') or [])} pieces")


def stage_look(cfg, name):
    d = cfg.look_dir(name)
    tka = os.path.join(d, 'tka')
    hits = [lk for lk in read_looks(cfg) if name in (lk.get('Name'), lk.get('Id'))]
    if len(hits) != 1:
        raise Fail(f'{len(hits)} looks are called {name!r}: see  python jodinms.py looks')
    say(f'look: exporting {name!r} from The Killing Antidote')
    shutil.rmtree(tka, ignore_errors=True)
    os.makedirs(tka)
    log = os.path.join(d, 'look.log')
    if os.path.exists(log):
        os.remove(log)
    sel = os.path.join(d, 'look.json')
    json.dump(hits, open(sel, 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
    cmd, env = tka_py(cfg, 'tka_look.py', sel, tka)
    run(cmd, log, show=('LOOK',), env=env)
    cmd, env = tka_py(cfg, 'tka_textures.py', tka)
    run(cmd, log, show=('TEX material', 'TEX skin', 'TEX make-up', 'TEX unreadable', 'TEX NOTE'), env=env)
    run(blender(cfg, 'tka_look_blend.py', tka, os.path.join(tka, 'look.blend'), os.path.join(tka, 'preview')),
        log, show=('BLEND',))
    say(f'  written to {tka}  (look at preview_front.png, preview_face.png before going on)')


def stage_fit(cfg, name):
    require_nms(cfg)
    d = cfg.look_dir(name)
    look_blend = need(os.path.join(d, 'tka', 'look.blend'), f'run  python jodinms.py look "{name}"  first')
    fit = os.path.join(d, 'fit')
    shutil.rmtree(fit, ignore_errors=True)
    os.makedirs(fit)
    say(f'fit: {name!r} onto the NMS skeleton')
    run(blender(cfg, 'fit_jodi.py', look_blend, os.path.join(cfg.nms_dir, 'skeleton.json'),
                os.path.join(fit, 'jodi_prop.blend'), '-', os.path.join(fit, 'skeleton_jodi.json')),
        os.path.join(d, 'fit.log'), show=('FIT scale', 'FIT off', 'FIT groups', 'FIT height'))
    need(os.path.join(fit, 'skeleton_jodi.json'), 'the fit did not finish, see fit.log')
    say(f'  written to {fit}')


def stage_mod(cfg, name):
    info = require_nms(cfg)
    d = cfg.look_dir(name)
    tka, fit = os.path.join(d, 'tka'), os.path.join(d, 'fit')
    hint = f'run  python jodinms.py look "{name}"  and  fit "{name}"  first'
    fit_blend = need(os.path.join(fit, 'jodi_prop.blend'), hint)
    skel_jodi = need(os.path.join(fit, 'skeleton_jodi.json'), hint)
    materials = need(os.path.join(tka, 'materials.json'), hint)
    nms, mxml = cfg.nms_dir, os.path.join(cfg.nms_dir, 'mxml')
    game_src = os.path.join(nms, 'game', *PC.split('/'))
    skel = os.path.join(nms, 'skeleton.json')
    mod = os.path.join(d, 'mod', MOD_NAME)
    log = os.path.join(d, 'mod.log')
    if os.path.exists(log):
        os.remove(log)
    shutil.rmtree(os.path.join(d, 'mod'), ignore_errors=True)
    say(f'mod: building {name!r} for game build {info["game_build"]}')
    base = {'MBINCOMPILER': cfg.mbc, 'SKEL': skel, 'SKEL_JODI': skel_jodi}

    say(' 1 mesh out of the fit (NMS axes, skin under clothes removed), body shape pose')
    mesh = os.path.join(fit, 'jodi_mesh.npz')
    run(blender(cfg, 'export_mesh.py', mesh, materials, blend=fit_blend), log, show=('EXPORT',))
    pose_mxml = os.path.join(fit, 'playercharacter_pose.anim.MXML')
    run(py('pose_anim.py', skel, skel_jodi, os.path.join(mxml, 'playercharacter_pose.anim.MXML'), pose_mxml),
        log, show=('POSE',), env=base)

    say(' 2 materials and texture atlases')
    tex = os.path.join(fit, 'jodi_tex.npz')
    env = dict(base, MATERIAL_TEMPLATE=os.path.join(mxml, 'buiinnertorso.material.MXML'))
    if cfg.hair_gain is not None:
        env['HAIR_GAIN'] = str(cfg.hair_gain)
    run(py('build_textures.py', mesh, tka, tex, mod), log, show=('ATLAS',), env=env)

    say(' 3 player character: all its meshes hidden, bones on Jodi, reference to the sub-scene')
    env = dict(base, GAME_SRC=game_src, SCENE_MXML=os.path.join(mxml, 'playercharacter.scene.MXML'),
               DESCRIPTOR_MXML=os.path.join(mxml, 'playercharacter.descriptor.MXML'), JODI_SCENE=SUB_SCENE)
    if cfg.jets:
        env.update(JETS=','.join(str(float(v)) for v in cfg.jets),
                   FIT_JSON=need(os.path.join(fit, 'fit.json'), f'run  python jodinms.py fit "{name}"  again'))
    run(py('build_mod.py', mod), log, show=('MOD',), env=env)

    say(' 4 Jodi as a sub-scene of her own')
    run(py('build_part.py', tex, mod), log, show=('PART',),
        env=dict(base, PART_SCENE=os.path.join(mxml, 'headatlas.scene.MXML'),
                 PART_GEOMETRY=os.path.join(mxml, 'headatlas.geometry.MXML'),
                 PART_DESCRIPTOR=os.path.join(mxml, 'headatlas.descriptor.MXML')))

    say(' 5 her bone lengths in every animation of the player character (own set, NPCs keep the originals)')
    anim = os.path.join(d, 'anim')
    key = f'{sha256(skel_jodi)} {info["game_build"]} {info.get("mbincompiler")}'
    stamp = os.path.join(anim, 'stamp.txt')
    if os.path.isfile(stamp) and open(stamp).read() == key:
        say('  animations of this skeleton and game build are already converted')
    else:
        shutil.rmtree(anim, ignore_errors=True)
        os.makedirs(anim)
        pak = os.path.join(cfg.nms, 'GAMEDATA', 'PCBANKS', info['anim_pak'])
        run(py('anim_lengths.py', pak, skel, skel_jodi, os.path.join(anim, 'work'), os.path.join(anim, 'mod')),
            log, show=('ANIM',), env=base)
        open(stamp, 'w').write(key)
    run(py('build_anims.py', mod), log, show=('ANIM',),
        env=dict(base, ANIM_MOD=os.path.join(anim, 'mod'), POSE_MXML=pose_mxml,
                 ENTITY_SRC=os.path.join(game_src, 'playercharacter', 'entities', 'playercharacter.entity.mbin'),
                 ANIMDATA_SRC=os.path.join(game_src, 'anims', 'character.animcomponent.data.mbin')))

    say(' 6 checks')
    run(py('check_streams.py', mod), log, show=('CHECK',))
    files = tree_hashes(mod)
    size = sum(os.path.getsize(os.path.join(mod, *f.split('/'))) for f in files)
    json.dump({'look': name, 'game_build': info['game_build'], 'mbincompiler': info.get('mbincompiler'),
               'built': datetime.datetime.now().isoformat(timespec='seconds'), 'bytes': size, 'files': files},
              open(os.path.join(d, 'mod', 'manifest.json'), 'w'), indent=1)
    say(f'  {len(files)} files, {size / 1e6:.0f} MB -> {mod}')
    say(f'  next: python jodinms.py install "{name}"   (the game must not run)')


def stage_preview(cfg, name):
    info = require_nms(cfg)
    d = cfg.look_dir(name)
    fit = os.path.join(d, 'fit')
    fit_blend = need(os.path.join(fit, 'jodi_prop.blend'), f'run  python jodinms.py fit "{name}"  first')
    out = os.path.join(d, 'preview')
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    log = os.path.join(d, 'preview.log')
    say(f'preview: {name!r} at rest and in animation frames')
    materials = os.path.join(d, 'tka', 'materials.json')
    run(blender(cfg, 'preview_fit.py', os.path.join(out, 'rest'), materials, blend=fit_blend), log, show=())
    paks = Paks(cfg)
    for rel, frames in PREVIEW_ANIMS:
        stem = rel.rsplit('/', 1)[-1]
        src = os.path.join(out, stem + '.anim.mbin')
        with open(src, 'wb') as f:
            f.write(paks.read(f'{PC}/anims/{rel}.anim.mbin'))
        mbc_convert(cfg, src, out, log)
        poses = os.path.join(out, stem + '.json')
        run(py('anim_frames.py', os.path.join(cfg.nms_dir, 'skeleton.json'), os.path.join(out, stem + '.anim.MXML'),
               poses, frames, os.path.join(fit, 'skeleton_jodi.json')), log, show=())
        run(blender(cfg, 'pose_preview.py', poses, os.path.join(out, stem), materials, blend=fit_blend), log, show=())
        for f in (src, os.path.join(out, stem + '.anim.MXML'), poses):
            os.remove(f)
    say(f'  {len(os.listdir(out))} pictures in {out}  (game build {info["game_build"]})')


# --- installing ---------------------------------------------------------------------------------------------------

def backup_installed(cfg):
    """Move the installed mod into build/backup/<time>/; returns the backup folder or None."""
    target = os.path.join(cfg.mods_dir(), MOD_NAME)
    if not os.path.isdir(target):
        return None
    dst = os.path.join(cfg.build, 'backup', datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
    os.makedirs(dst)
    before = tree_hashes(target)
    shutil.copytree(target, os.path.join(dst, MOD_NAME))
    if tree_hashes(os.path.join(dst, MOD_NAME)) != before:
        raise Fail(f'the backup in {dst} differs from the installed mod; nothing was changed in the game folder')
    shutil.rmtree(target)
    return dst


def refuse_while_running():
    if nms_running():
        raise Fail('No Man\'s Sky is running: close the game first (a mod changed under a running game can crash it)')


def stage_install(cfg, name):
    d = cfg.look_dir(name)
    mod = need(os.path.join(d, 'mod', MOD_NAME), f'run  python jodinms.py mod "{name}"  first')
    manifest = json.load(open(need(os.path.join(d, 'mod', 'manifest.json'), 'the build did not finish')))
    now = nms_build_id(cfg)
    if manifest['game_build'] != now:
        raise Fail(f'this mod was built for game build {manifest["game_build"]}, the game is now {now}: rebuild it '
                   '(see "After a game update" in README.md)')
    if tree_hashes(mod) != manifest['files']:
        raise Fail('the mod folder differs from its manifest: build it again')
    refuse_while_running()
    saved = backup_installed(cfg)
    if saved:
        say(f'install: previous mod saved to {saved}')
    target = os.path.join(cfg.mods_dir(), MOD_NAME)
    os.makedirs(cfg.mods_dir(), exist_ok=True)
    shutil.copytree(mod, target)
    if tree_hashes(target) != manifest['files']:
        raise Fail(f'the copy in {target} differs from the build: copy again (disk full?)')
    say(f'install: {name!r}, {len(manifest["files"])} files -> {target}')


def stage_uninstall(cfg):
    refuse_while_running()
    saved = backup_installed(cfg)
    say(f'uninstall: mod moved to {saved}' if saved else 'uninstall: no mod installed')


def stage_status(cfg):
    say(f'game build      {nms_build_id(cfg)}' + ('' if nms_build_id(cfg) in VALIDATED_BUILDS else '  (not validated)'))
    info = nms_info(cfg)
    say(f'extracted files {info["game_build"] + ", " + str(info.get("mbincompiler")) if info else "none"}')
    target = os.path.join(cfg.mods_dir(), MOD_NAME)
    installed = tree_hashes(target) if os.path.isdir(target) else None
    say(f'installed mod   {len(installed)} files' if installed else 'installed mod   none')
    known = False
    for d in sorted(glob.glob(os.path.join(glob.escape(cfg.build), 'looks', '*'))):
        parts = [n for n in ('tka', 'fit', 'mod') if os.path.isdir(os.path.join(d, n))]
        line = f'look folder     {os.path.basename(d):20s} {" ".join(parts) or "empty"}'
        mf = os.path.join(d, 'mod', 'manifest.json')
        if os.path.isfile(mf):
            m = json.load(open(mf))
            line += f'   "{m["look"]}", built {m["built"]} for {m["game_build"]}'
            if installed and installed == m['files']:
                line += '   <- installed'
                known = True
        say(line)
    if installed and not known:
        say('                the installed mod is none of the builds above')
    say(f'game running    {"yes" if nms_running() else "no"}')


# --- doctor -------------------------------------------------------------------------------------------------------

def stage_doctor(cfg):
    ok = True

    def line(good, what, detail=''):
        nonlocal ok
        ok = ok and good is not False
        say(f'{"ok   " if good else "NOTE " if good is None else "FAIL "} {what}' + (f': {detail}' if detail else ''))

    line(sys.version_info >= (3, 12), 'Python', sys.version.split()[0] + ' (3.12 or newer)')
    for mod_name in ('numpy', 'PIL', 'etcpak', 'zstandard'):
        try:
            __import__(mod_name)
            line(True, f'Python package {mod_name}')
        except ImportError as e:
            line(False, f'Python package {mod_name}', f'{e}; pip install -r requirements.txt')
    # No Man's Sky
    if cfg.nms and os.path.isfile(nms_exe(cfg)):
        b = nms_build_id(cfg)
        line(True if b in VALIDATED_BUILDS else None, 'No Man\'s Sky', f'build {b}'
             + ('' if b in VALIDATED_BUILDS else f' - not played with the mod yet (validated: {", ".join(VALIDATED_BUILDS)})'))
        n = len(glob.glob(os.path.join(glob.escape(cfg.nms), 'GAMEDATA', 'PCBANKS', 'NMSARC.*.pak')))
        line(n > 0, 'game archives', f'{n} NMSARC.*.pak')
    else:
        line(False, 'No Man\'s Sky', f'[nms] game_dir = {cfg.nms!r}: no Binaries/NMS.exe there')
    if cfg.mbc and os.path.isfile(cfg.mbc):
        v = subprocess.run([cfg.mbc, 'version'], capture_output=True, text=True).stdout.strip()
        line(bool(v), 'MBINCompiler', (v or 'does not answer "version"') + ' (must belong to your game version; '
             '`nms` tests it)')
    else:
        line(False, 'MBINCompiler', f'[nms] mbincompiler = {cfg.mbc!r} does not exist')
    # Blender
    try:
        v = subprocess.run([cfg.blender, '--version'], capture_output=True, text=True).stdout.splitlines()[0]
        m = re.search(r'(\d+)\.(\d+)', v)
        line(bool(m) and (int(m.group(1)), int(m.group(2))) >= (5, 0), 'Blender', v + ' (5.0 or newer; made with 5.3)')
    except (OSError, IndexError) as e:
        line(False, 'Blender', f'[tools] blender = {cfg.blender!r}: {e}')
    # the reader library and The Killing Antidote
    try:
        info = tka_env(cfg)
    except Fail as e:
        info = {'error': str(e)}
    if info.get('error'):
        line(False, 'Reader library (tkaread)', info['error'])
    else:
        line(True, 'Reader library (tkaread)', f'{info["tkaread"]}, Python {info["python"]}, '
             f'numpy {info["numpy"]}, Pillow {info["pillow"]}')
        line(info.get('internals', False), 'Readers the export uses',
             '' if info.get('internals') else 'missing: ' + ', '.join(info.get('missing', [])))
        line(info.get('oodle', False), 'Oodle library',
             'loads and decodes its self test' if info.get('oodle') else
             f'{info.get("oodle_error", "not checked")}: game paks unreadable')
        line(bool(info.get('game')), 'The Killing Antidote', f'{info.get("game")}, {info.get("paks", 0)} game paks'
             if info.get('game') else 'not found through Steam: set [tka] game_dir')
        try:
            line(True, 'AltUI looks', f'{len(read_looks(cfg))} looks in {looks_sav(cfg)}')
        except Fail as e:
            line(False, 'AltUI looks', str(e))
    line(None if nms_running() else True, 'No Man\'s Sky running', 'yes - install will refuse' if nms_running() else 'no')
    say('\neverything needed is there' if ok else '\nfix the FAIL lines first')
    return 0 if ok else 1


# --- command line -------------------------------------------------------------------------------------------------

def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='replace')
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0], epilog='\n'.join(__doc__.split('\n')[1:]),
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--config', default=os.path.join(ROOT, 'config.toml'))
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('doctor', 'looks', 'status', 'uninstall'):
        sub.add_parser(name)
    sub.add_parser('nms').add_argument('--force', action='store_true', help='extract again')
    for name in ('look', 'fit', 'mod', 'all', 'preview', 'install'):
        sub.add_parser(name).add_argument('look', help='name of a look as `looks` prints it')
    a = ap.parse_args(argv)
    try:
        cfg = Config(a.config)
        if a.cmd == 'doctor':
            return stage_doctor(cfg)
        if a.cmd == 'looks':
            stage_looks(cfg)
        elif a.cmd == 'status':
            stage_status(cfg)
        elif a.cmd == 'nms':
            stage_nms(cfg, a.force)
        elif a.cmd == 'uninstall':
            stage_uninstall(cfg)
        elif a.cmd == 'all':
            stage_nms(cfg)
            stage_look(cfg, a.look)
            stage_fit(cfg, a.look)
            stage_mod(cfg, a.look)
        else:
            {'look': stage_look, 'fit': stage_fit, 'mod': stage_mod, 'preview': stage_preview,
             'install': stage_install}[a.cmd](cfg, a.look)
        return 0
    except Fail as e:
        say(f'\nSTOP: {e}')
        return 1
    except BrokenPipeError:                       # the output was piped into a program that stopped reading (| head)
        sys.stdout = None
        return 1


if __name__ == '__main__':
    sys.exit(main())
