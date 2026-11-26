"""The converters and the pak / asset library of AltUI (a release tag), copied unchanged - never edit them here.
oodle_kraken.py is left out: tkaread.oodle_native takes its name. They import each other flat (import pakio), so
this folder goes onto sys.path."""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
if "oodle_native" not in sys.modules:      # pak11_extract decodes Oodle through these two module names: both are
    from tkaread import oodle_native    # tkaread.oodle_native, so there is one decoder
    sys.modules["oodle_native"] = oodle_native
    sys.modules["oodle_kraken"] = oodle_native


def source_info():
    """The AltUI version the copies come from (first line of SOURCE.txt, "AltUI <version>"); "unknown" without it."""
    try:
        with open(os.path.join(HERE, "SOURCE.txt"), encoding="utf-8") as f:
            return f.readline().strip() or "unknown"
    except OSError:
        return "unknown"
