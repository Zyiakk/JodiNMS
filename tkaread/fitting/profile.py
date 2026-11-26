"""Per-step timings: a generic step timer. A Profile collects steps (with Profile.step(name, **info), or Profile.add
with a time measured elsewhere); report() -> [{"step", "seconds", "count", "cache_hits", "info": [the info of each
call]}] in order of first use. The code on the way records through the module's step(), which goes to the profile
active on this thread (active(p)) and does nothing without one, so a run without a profile pays nothing but a lookup.
A profile kept in another process can hand its report back; merge() adds it.

The steps these readers record: pak_index (opening a pak's index), pak_read (a package read from a pak), props_read (a
package's tagged properties)."""
import threading, time
from contextlib import contextmanager

INFO_KEEP = 200             # info entries kept per step (a long run reads thousands of packages)


class Profile:
    def __init__(self):
        self._steps = {}
        self._lock = threading.Lock()

    def add(self, name, seconds, **info):
        with self._lock:
            s = self._steps.setdefault(name, {"step": name, "seconds": 0.0, "count": 0, "cache_hits": 0, "info": []})
            s["seconds"] += float(seconds)
            s["count"] += 1
            if info.get("cache_hit"):
                s["cache_hits"] += 1
            if info and len(s["info"]) < INFO_KEEP:
                s["info"].append(dict(info, seconds=round(float(seconds), 6)))

    @contextmanager
    def step(self, name, **info):
        t = time.perf_counter()
        try:
            yield info                       # the step may add to its info while it runs (e.g. cache_hit)
        finally:
            self.add(name, time.perf_counter() - t, **info)

    def merge(self, report):
        """Adds another profile's report (a worker's)."""
        with self._lock:
            for r in report or []:
                s = self._steps.setdefault(r["step"], {"step": r["step"], "seconds": 0.0, "count": 0, "cache_hits": 0,
                                                       "info": []})
                s["seconds"] += float(r.get("seconds") or 0.0)
                s["count"] += int(r.get("count") or 0)
                s["cache_hits"] += int(r.get("cache_hits") or 0)
                s["info"].extend(list(r.get("info") or [])[:max(0, INFO_KEEP - len(s["info"]))])

    def report(self):
        with self._lock:
            return [dict(s, seconds=round(s["seconds"], 6), info=list(s["info"])) for s in self._steps.values()]


_local = threading.local()


def current():
    """The profile active on this thread, or None."""
    return getattr(_local, "profile", None)


@contextmanager
def active(p):
    """Makes p the profile of this thread's steps while the block runs (p None: none)."""
    before = current()
    _local.profile = p
    try:
        yield p
    finally:
        _local.profile = before


@contextmanager
def step(name, **info):
    """A step of the active profile; nothing without one."""
    p = current()
    if p is None:
        yield info
        return
    with p.step(name, **info) as i:
        yield i


def add(name, seconds, **info):
    p = current()
    if p is not None:
        p.add(name, seconds, **info)
