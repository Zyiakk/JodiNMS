"""Shared by the scripts that read The Killing Antidote through the bundled reader library (tkaread; tka_look.py,
tka_textures.py).

They need the package tkaread on the path (PYTHONPATH=<this package's folder>) and numpy and Pillow in the same
Python. Everything is read only: the installation is mounted the way the game loads it (Content/Paks, ~mods, Mods)
by the readers of tkaread.
"""
import os
import sys

from tkaread import gamedir
from tkaread.fitting import mounts


def mount():
    """(game paths, mounted game) of the installed game: TKA_GAME_DIR if set, else found through Steam."""
    root = gamedir.normalize(os.environ.get('TKA_GAME_DIR')) or gamedir.find_game()
    if not root:
        sys.exit('The Killing Antidote was not found through Steam: set TKA_GAME_DIR (config: [tka] game_dir)')
    gp = gamedir.paths(root)
    start, dlc = mounts.installed(gp)
    return gp, mounts.Game(start, dlc, gp.game_paks()[0])
