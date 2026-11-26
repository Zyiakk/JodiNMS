"""Readers for Jodi's look: a clothes mod's pieces on her."""
import re, sys

_SUFFIX = re.compile(r"^(.+?)_\d+_[0-9A-F]{32}$")


def plain(row):
    """A table row with the field names a user-defined struct gives them (Name_<n>_<GUID>) cut back to Name."""
    out = {}
    for k, v in row.items():
        m = _SUFFIX.match(k)
        out[m.group(1) if m else k] = v
    return out


_log_sink = None


def set_log_sink(fn):
    """Where log() lines go (None: stderr). An application that runs the readers in jobs sets its own."""
    global _log_sink
    _log_sink = fn


def log(line):
    """A line for whoever runs the readers: something was missing or unreadable and the result says less for it."""
    if _log_sink is not None:
        _log_sink(line)
    else:
        print(line, file=sys.stderr)
