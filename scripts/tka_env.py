"""Report the environment the look export would run in, as one line of JSON (used by jodinms.py doctor).

  PYTHONPATH=<this package's folder> python scripts/tka_env.py

Keys: python, numpy, pillow, tkaread (version of the bundled reader library), tkaread_path, internals (the functions
tka_look.py and tka_textures.py call are there), oodle (the native Oodle library loads and decodes its self-test
files; else oodle_error says why), game (The Killing Antidote's folder), paks, saves (the game's SaveGames folder) - or
error. texture2ddecoder and Cryptodome (pycryptodomex) are imported here too, so that a missing one shows now.
"""
import json
import os
import sys

out = {'python': sys.version.split()[0]}
try:
    import numpy
    import PIL
    import texture2ddecoder                           # noqa: F401  (tkaread decodes textures with it)
    import Cryptodome                                 # noqa: F401  (tkaread decrypts the game's pak index with it)
    out['numpy'], out['pillow'] = numpy.__version__, PIL.__version__
    import tkaread
    from tkaread import gamedir, oodle_native
    from tkaread.converters import bodyscale_groups
    from tkaread.fitting import bodystate, gamevalues, hair, items, makeup, material, mounts, pose, wardrobe
    from tkaread.fitting.props import dump_bytes
    from tkaread.fitting.sources import material_paths
    from tkaread.formats import morphtarget, skelmesh, texdecode, texture2d
    out['tkaread'] = tkaread.__version__
    out['tkaread_path'] = os.path.dirname(os.path.abspath(tkaread.__file__))
    wanted = [(makeup, '_Tables'), (makeup, '_load'), (makeup, 'draws'), (makeup, 'overrides'), (makeup, 'complete'),
              (texdecode, 'faces'), (material, 'material_chain'), (material, 'collect'), (material, 'describe'),
              (material, 'color_with'), (pose, 'posed_locals'), (pose, 'clothes_matrices'), (pose, 'Skeleton'),
              (pose, 'Heel'), (hair, 'resolve'), (bodystate, 'evaluate'), (items, 'list_items'),
              (wardrobe, 'types_from_table'), (gamevalues, 'read'), (mounts, 'Game'), (mounts, 'installed'),
              (skelmesh, 'read'), (morphtarget, 'read_package'), (texture2d, 'parse'), (bodyscale_groups, 'GROUPS')]
    missing = ['%s.%s' % (m.__name__.rsplit('.', 1)[-1], n) for m, n in wanted if not hasattr(m, n)]
    out['internals'] = not missing
    if missing:
        out['missing'] = missing
    try:
        r = oodle_native.check()
        out['oodle'] = bool(r) and all(r.values())
        if not out['oodle']:
            out['oodle_error'] = ('not available: ' + oodle_native.reason if not oodle_native.available()
                                  else 'self test failed: ' + ', '.join(k for k, v in (r or {}).items() if not v))
    except Exception as e:                            # a library that cannot load or decode
        out['oodle'], out['oodle_error'] = False, '%s: %s' % (type(e).__name__, e)
    root = gamedir.normalize(os.environ.get('TKA_GAME_DIR')) or gamedir.find_game()
    out['game'] = root
    if root:
        gp = gamedir.paths(root)
        out['paks'] = len(gp.game_paks())
        out['saves'] = gamedir.saves_dir(gp)
except Exception as e:                                # whatever is wrong, the caller gets a line it can show
    out['error'] = '%s: %s' % (type(e).__name__, e)
print(json.dumps(out))
