"""Putting clothes on Jodi as the game does (Wear The Clothes, read from its bytecode): an unknown slot does nothing; a
piece already worn changes nothing; for each of the new piece's IncompatibleTypes the first worn piece of that type comes
off (take off clothes), then every worn piece whose type lists the new piece's type; a slot without flag bit 1 holds one
piece (its first worn piece comes off). Slot names compare without case, as FNames do (mods write `bra`, `boots`).
With ignore_compatible (Wear These Clothes: Default Clothes, a save's clothes) IncompatibleTypes are not looked at; the
one-piece slot still is.

The underwear rule (check clothes covering, Character_Player_Base), read from the install (fitting.gamevalues
"covering": [[type, default row, [Covering values]], ...]): when the game state does not allow nudity and no worn
piece's ClothesTypeTable.Covering is one of a rule's values, wear clothes of type(type, default row): the piece of that
type worn last (Wear Clothes Last, set by every Wear The Clothes) if it can be worn, else the default row. Every rule is
decided before any is put on. Without the rule read (no game, not understood) nothing is put on.

The heel as Clothes_Comp sets it: Wear of a piece whose slot has the
MorphWeightType HEEL_TYPE (by its display name; the enum's values are read from the install, fitting.gamevalues
"morph_types") sets Set Heel Height(HeelHeight, Thickness) and Feet Additive = MorphWeight; Take off of such a piece sets all three to
0 - also when another such piece stays on (the game does so). What comes off for a new piece comes off first."""
from tkaread.fitting import plain, pose

HEEL_TYPE = "Feet And Heel"           # the MorphWeightType of the slots Clothes_Comp sets the heel for
BREAST_TYPE = "Breast"                # the MorphWeightType of the pieces update body mask takes for the breasts


def _enum_value(v):
    """A ByteProperty with a user-defined enum as the table dump gives it ("MorphWeightType::NewEnumerator2"), or a number.
    A UserDefinedEnum names its values NewEnumerator<n> with the value n (as the editor creates them)."""
    if isinstance(v, (int, float)):
        return int(v)
    tail = str(v or "").rsplit("::", 1)[-1]
    num = tail[len("NewEnumerator"):] if tail.startswith("NewEnumerator") else ""
    return int(num) if num.isdigit() else 0


def types_from_table(rows, morph_types=None):
    """{slot: rules} of ClothesTypeTable's rows; morph_types: {value (str): display name} of the MorphWeightType enum
    (fitting.gamevalues "morph_types"), which names each slot's "MorphWeightName" (None: not known)."""
    names = {str(k): str(v) for k, v in (morph_types or {}).items()}
    out = {}
    for slot, row in rows.items():
        r = plain(row)
        out[slot] = {"IncompatibleTypes": list(r.get("IncompatibleTypes") or []), "Flag": int(r.get("Flag") or 0),
                     "Group": r.get("Group") or "", "MorphWeightType": _enum_value(r.get("MorphWeightType")),
                     "MorphWeightName": names.get(str(_enum_value(r.get("MorphWeightType")))),
                     "Covering": _enum_value(r.get("Covering")),
                     # On Player Wear Clothes takes it when the piece's own CameraFocus is 0
                     "CameraFocus": int(r.get("CameraFocus") or 0)}
    return out


def defaults(covering, rows):
    """{type: (id, slot, heel)} of each rule's default row (covering: fitting.gamevalues "covering"; rows: {row name in
    lower case: item with id, slot, heel}), for the rows there are."""
    out = {}
    for kind, row, _values in covering or []:
        it = rows.get(str(row).lower())
        if it is not None:
            out[kind] = (it["id"], it["slot"], it.get("heel"))
    return out


class Wardrobe:
    def __init__(self, types, nude_allowed=True, covering=None):
        self.types = types
        self.covering = [(str(k), {int(v) for v in vals}) for k, _row, vals in covering or []]
        self.nude_allowed = nude_allowed                  # TKA_GameState_Base.Allow Naked (Is Nude Allowed)
        self._last = {}                                   # slot in lower case -> (item id, slot, heel) worn last there
        self.key = {s.lower(): s for s in types}
        self._worn = []                                  # [(item id, slot)] in the order put on
        self._heel = pose.Heel()

    def _heel_slot(self, slot):
        return self.types[slot].get("MorphWeightName") == HEEL_TYPE

    def wear(self, item_id, slot, heel=None, ignore_compatible=False):
        """heel: the row's (HeelHeight, Thickness, MorphWeight); None counts as zeros. ignore_compatible: as Wear These
        Clothes, only the one-piece slot takes off. Returns what came off, None for a slot the game does not have."""
        given = slot
        slot = self.key.get((slot or "").lower())
        if slot is None:
            return None
        if any(i == item_id for i, _s in self._worn):
            return []
        self._last[slot.lower()] = (item_id, given, heel)     # Wear Clothes Last[type] = name, before the piece goes on
        off = []

        def first_of(kind):                               # Get Clothes Component(type): the first worn piece of it
            return next((i for i, s in self._worn if s.lower() == kind.lower()), None)

        def take(i):
            if i is not None:
                self.take_off(i)
                off.append(i)
        if not ignore_compatible:
            for kind in self.types[slot].get("IncompatibleTypes") or []:     # take off clothes(type), one piece each
                take(first_of(str(kind)))
            for i, s in list(self._worn):                 # every worn piece whose type lists the new one
                if any(str(k).lower() == slot.lower() for k in self.types[s].get("IncompatibleTypes") or []):
                    take(i)
        if not self.types[slot].get("Flag", 0) & 1:       # Flag bit 1 clear: the slot holds one piece
            take(first_of(slot))
        self._worn.append((item_id, slot))
        if self._heel_slot(slot):
            self._heel = pose.Heel(*(heel or (0.0, 0.0, 0.0)))
        return off

    def take_off(self, item_id):
        if any(i == item_id and self._heel_slot(s) for i, s in self._worn):
            self._heel = pose.Heel()
        self._worn = [(i, s) for i, s in self._worn if i != item_id]

    def take_off_all(self):
        for i in [i for i, _s in self._worn]:
            self.take_off(i)

    def heel(self):
        """pose.Heel of what the pieces put on and taken off so far left behind."""
        return self._heel

    def worn(self):
        return [i for i, _s in self._worn]

    def check_covering(self, fallback):
        """check clothes covering: when nudity is not allowed, for each rule no worn piece covers, wear clothes of its
        type: the piece of that type worn last, else the default; all decided before any is put on. fallback: {type:
        (id, slot, heel)} of the rules' default rows (defaults()). Returns the ids put on."""
        if self.nude_allowed:
            return []
        worn = [self.types[s].get("Covering", 0) for _i, s in self._worn]
        need = [k for k, values in self.covering if not any(c in values for c in worn)]
        put = []
        for kind in need:
            for cand in (self._last.get(kind.lower()), fallback.get(kind)):
                if cand and self.wear(*cand) is not None:
                    put.append(cand[0])
                    break
        return put
