"""Blueprint bytecode (Kismet script) of cooked UE 4.27 packages, read at run time from the player's install: the
functions of a package as statement lists, so that a Blueprint's literals (the constants its graph passes to a call)
are taken from the game the player has instead of being carried along.

The script of a UFunction export is stored after its UStruct header (UObject's tagged properties and GUID flag,
SuperStruct, Children, the FProperty list, the script's in-memory and on-disk sizes). The expressions follow EExprToken
and FKismetBytecodeDisassembler's operand layout ((engine) CoreUObject/Public/UObject/Script.h,
CoreUObject/Private/UObject/ScriptSerialization.h); on disk an object reference is an FPackageIndex (4 bytes), an FName
an index and number (8), a property an FFieldPath (path of FNames, owner index); in memory they take 8, 12 and 8
bytes, the offsets the jumps name (Statement.at and every jump target are in-memory offsets).

Only reading; nothing is kept in the repo of what is read."""
import struct

import tkaread.converters  # noqa: F401  (puts the converters on sys.path)
from uasset_props import clsname, read_summary_bytes
from tkaread.fitting.tablerows import _skip_property
from tkaread.formats.props import Reader


class KismetError(ValueError):
    """A script the reader does not understand (an opcode it does not know, a statement past the script's end)."""


_VARIABLES = {0x00: "LocalVariable", 0x01: "InstanceVariable", 0x02: "DefaultVariable", 0x48: "LocalOutVariable",
              0x6C: "ClassSparseDataVariable"}
_PLAIN = {0x0B: "Nothing", 0x15: "EndParmValue", 0x16: "EndFunctionParms", 0x17: "Self", 0x25: "IntZero",
          0x26: "IntOne", 0x27: "True", 0x28: "False", 0x2A: "NoObject", 0x2D: "NoInterface", 0x30: "EndStructConst",
          0x32: "EndArray", 0x3A: "EndSet", 0x3C: "EndMap", 0x3E: "EndSetConst", 0x40: "EndMapConst",
          0x4D: "PopExecutionFlow", 0x50: "Breakpoint", 0x53: "EndOfScript", 0x5A: "WireTracepoint",
          0x5E: "Tracepoint", 0x66: "EndArrayConst"}
_CALLS_BY_NAME = {0x1B: "VirtualFunction", 0x45: "LocalVirtualFunction"}
_CALLS_BY_REF = {0x1C: "FinalFunction", 0x46: "LocalFinalFunction", 0x68: "CallMath", 0x63: "CallMulticastDelegate"}
_LET_PAIRS = {0x14: "LetBool", 0x5F: "LetObj", 0x60: "LetWeakObjPtr", 0x44: "LetDelegate", 0x43: "LetMulticastDelegate",
              0x5C: "AddMulticastDelegate", 0x62: "RemoveMulticastDelegate", 0x6B: "ArrayGetByRef"}
_CASTS = {0x13: "MetaCast", 0x2E: "DynamicCast", 0x52: "ObjToInterfaceCast", 0x54: "CrossInterfaceCast",
          0x55: "InterfaceToObjCast"}
_CONTEXTS = {0x12: "ClassContext", 0x19: "Context", 0x1A: "Context_FailSilent"}


class Ex:
    """One expression: op (EExprToken's name without EX_), at (its in-memory offset) and the operands as attributes
    (value, name, fn, args, var, expr, target, ...)."""

    def __init__(self, op, at, **kw):
        self.op, self.at = op, at
        self.__dict__.update(kw)

    def __repr__(self):
        rest = ", ".join("%s=%r" % (k, v) for k, v in self.__dict__.items() if k not in ("op", "at"))
        return "%s@%d(%s)" % (self.op, self.at, rest)


class _Script:
    def __init__(self, data, names, imps, exps):
        self.d, self.names, self.imps, self.exps = data, names, imps, exps
        self.p = 0
        self.mem = 0

    def _take(self, fmt, mem=None):
        v = struct.unpack_from(fmt, self.d, self.p)
        n = struct.calcsize(fmt)
        self.p += n
        self.mem += n if mem is None else mem
        return v[0] if len(v) == 1 else v

    def u8(self):
        return self._take("<B")

    def u16(self):
        return self._take("<H")

    def i32(self):
        return self._take("<i")

    def u32(self):
        return self._take("<I")

    def f32(self):
        return self._take("<f")

    def _fname_at(self):
        i, num = struct.unpack_from("<ii", self.d, self.p)
        if not 0 <= i < len(self.names):
            raise KismetError("name index %d out of the name table" % i)
        return self.names[i] + ("_%d" % (num - 1) if num else "")

    def fname(self):
        n = self._fname_at()
        self.p += 8
        self.mem += 12                                  # FScriptName in memory
        return n

    def objref(self):
        i = self._take("<i", 8)
        if i < 0:
            if -i - 1 >= len(self.imps):
                raise KismetError("import %d out of the import table" % i)
            return self.imps[-i - 1][3]
        if i > 0:
            if i - 1 >= len(self.exps):
                raise KismetError("export %d out of the export table" % i)
            return self.exps[i - 1][0]
        return None

    def field(self):
        """FFieldPath: [FName...] and its owner; -> the last name (the property's)."""
        n = struct.unpack_from("<i", self.d, self.p)[0]
        self.p += 4
        if not 0 <= n < 64:
            raise KismetError("field path of %d names" % n)
        path = []
        for _i in range(n):
            path.append(self._fname_at())
            self.p += 8
        self.p += 4                                      # ResolvedOwner
        self.mem += 8                                    # an FProperty* in memory
        return path[-1] if path else None

    def cstring(self, wide):
        size = 2 if wide else 1
        end = self.p
        while self.d[end:end + size] != b"\0" * size:
            end += size
            if end >= len(self.d):
                raise KismetError("string past the script's end")
        raw = self.d[self.p:end]
        n = end + size - self.p
        self.p += n
        self.mem += n
        return raw.decode("utf-16-le" if wide else "latin1")

    def until(self, end_op):
        out = []
        while True:
            e = self.expr()
            if e.op == end_op:
                return out
            out.append(e)

    def expr(self):
        if self.p >= len(self.d):
            raise KismetError("expression past the script's end")
        at = self.mem
        op = self.u8()
        if op in _VARIABLES:
            return Ex(_VARIABLES[op], at, name=self.field())
        if op in _PLAIN:
            return Ex(_PLAIN[op], at)
        if op in _CALLS_BY_NAME:
            name = self.fname()
            return Ex(_CALLS_BY_NAME[op], at, fn=name, args=self.until("EndFunctionParms"))
        if op in _CALLS_BY_REF:
            fn = self.objref()
            return Ex(_CALLS_BY_REF[op], at, fn=fn, args=self.until("EndFunctionParms"))
        if op in _LET_PAIRS:
            return Ex(_LET_PAIRS[op], at, var=self.expr(), expr=self.expr())
        if op in _CASTS:
            cls = self.objref()
            return Ex(_CASTS[op], at, cls=cls, target=self.expr())
        if op in _CONTEXTS:
            obj = self.expr()
            self.u32()                                      # skip offset
            prop = self.field()
            return Ex(_CONTEXTS[op], at, obj=obj, prop=prop, expr=self.expr())
        if op == 0x04:
            return Ex("Return", at, expr=self.expr())
        if op == 0x06:
            return Ex("Jump", at, target=self.u32())
        if op == 0x07:
            return Ex("JumpIfNot", at, target=self.u32(), cond=self.expr())
        if op == 0x09:
            self.u16(); self.u8()
            return Ex("Assert", at, expr=self.expr())
        if op == 0x0F:
            self.field()
            return Ex("Let", at, var=self.expr(), expr=self.expr())
        if op == 0x18:
            self.u32()
            return Ex("Skip", at, expr=self.expr())
        if op == 0x1D:
            return Ex("IntConst", at, value=self.i32())
        if op == 0x1E:
            return Ex("FloatConst", at, value=self.f32())
        if op == 0x1F:
            return Ex("StringConst", at, value=self.cstring(False))
        if op == 0x34:
            return Ex("UnicodeStringConst", at, value=self.cstring(True))
        if op == 0x20:
            return Ex("ObjectConst", at, value=self.objref())
        if op == 0x21:
            return Ex("NameConst", at, value=self.fname())
        if op == 0x22:
            pitch, yaw, roll = self._take("<3f")
            return Ex("RotationConst", at, value=(pitch, yaw, roll))
        if op == 0x23:
            return Ex("VectorConst", at, value=self._take("<3f"))
        if op == 0x24:
            return Ex("ByteConst", at, value=self.u8())
        if op == 0x2C:
            return Ex("IntConstByte", at, value=self.u8())
        if op == 0x35:
            return Ex("Int64Const", at, value=self._take("<q"))
        if op == 0x36:
            return Ex("UInt64Const", at, value=self._take("<Q"))
        if op == 0x2B:
            return Ex("TransformConst", at, value=self._take("<10f"))
        if op == 0x29:
            kind = self.u8()
            if kind == 0:
                return Ex("TextConst", at, value="")
            if kind == 1:
                return Ex("TextConst", at, value=[self.expr(), self.expr(), self.expr()])
            if kind in (2, 3):
                return Ex("TextConst", at, value=[self.expr()])
            if kind == 4:
                self.objref()
                return Ex("TextConst", at, value=[self.expr(), self.expr()])
            raise KismetError("text literal type %d" % kind)
        if op == 0x2F:
            cls = self.objref()
            self.i32()                                      # serialized size
            return Ex("StructConst", at, cls=cls, args=self.until("EndStructConst"))
        if op == 0x31:
            return Ex("SetArray", at, var=self.expr(), args=self.until("EndArray"))
        if op == 0x39:
            var = self.expr(); self.i32()
            return Ex("SetSet", at, var=var, args=self.until("EndSet"))
        if op == 0x3B:
            var = self.expr(); self.i32()
            return Ex("SetMap", at, var=var, args=self.until("EndMap"))
        if op == 0x3D:
            self.field(); self.i32()
            return Ex("SetConst", at, args=self.until("EndSetConst"))
        if op == 0x3F:
            self.field(); self.field(); self.i32()
            return Ex("MapConst", at, args=self.until("EndMapConst"))
        if op == 0x65:
            self.field(); self.i32()
            return Ex("ArrayConst", at, args=self.until("EndArrayConst"))
        if op == 0x33:
            return Ex("PropertyConst", at, name=self.field())
        if op == 0x38:
            kind = self.u8()
            return Ex("PrimitiveCast", at, kind=kind, target=self.expr())
        if op == 0x42:
            prop = self.field()
            return Ex("StructMemberContext", at, prop=prop, expr=self.expr())
        if op == 0x4B:
            return Ex("InstanceDelegate", at, name=self.fname())
        if op == 0x4C:
            return Ex("PushExecutionFlow", at, target=self.u32())
        if op == 0x4E:
            return Ex("ComputedJump", at, expr=self.expr())
        if op == 0x4F:
            return Ex("PopExecutionFlowIfNot", at, cond=self.expr())
        if op == 0x51:
            return Ex("InterfaceContext", at, expr=self.expr())
        if op == 0x5B:
            return Ex("SkipOffsetConst", at, value=self.u32())
        if op == 0x5D:
            return Ex("ClearMulticastDelegate", at, expr=self.expr())
        if op == 0x61:
            name = self.fname()
            return Ex("BindDelegate", at, name=name, delegate=self.expr(), obj=self.expr())
        if op == 0x64:
            prop = self.field()
            return Ex("LetValueOnPersistentFrame", at, prop=prop, expr=self.expr())
        if op == 0x67:
            return Ex("SoftObjectConst", at, expr=self.expr())
        if op == 0x6D:
            return Ex("FieldPathConst", at, expr=self.expr())
        if op == 0x69:
            n = self.u16(); self.u32()
            index = self.expr()
            cases = []
            for _i in range(n):
                value = self.expr(); self.u32()
                cases.append((value, self.expr()))
            return Ex("SwitchValue", at, index=index, cases=cases, default=self.expr())
        raise KismetError("opcode 0x%02x at %d" % (op, self.p - 1))


def _script_bytes(data, names, imps, exps, soff):
    """The on-disk script of the UStruct export at soff (its header as UStruct::Serialize writes it in 4.27)."""
    r = Reader(data, names, imps, exps)
    r.p = soff
    r.props()
    r.i32()                                              # bHasGuid flag (UObject::Serialize)
    r.i32()                                              # SuperStruct
    n = r.i32()                                          # Children
    r.p += 4 * n
    for _i in range(r.i32()):                            # ChildProperties
        _skip_property(r)
    r.i32()                                              # bytecode size in memory
    size = r.i32()                                       # on disk
    if size < 0 or r.p + size > len(data):
        raise KismetError("script of %d bytes past the export" % size)
    return data[r.p:r.p + size]


def functions(ua, ue, only=None):
    """{function name: [Ex, ...] its statements in order} of the Function exports of a package (.uasset and .uexp
    bytes); only: these names (others are not decoded). KismetError for a script that is not understood."""
    d, names, imps, exps, _total = read_summary_bytes(ua)
    data = d + ue
    out = {}
    for (on, cls, _sup, _outer, ssz, soff) in exps:
        if clsname(cls, imps, exps) != "Function" or ssz == 0 or (only is not None and on not in only):
            continue
        try:
            raw = _script_bytes(data, names, imps, exps, soff)
        except (struct.error, IndexError, KeyError, UnicodeDecodeError) as e:
            raise KismetError("%s: header: %s: %s" % (on, type(e).__name__, e)) from None
        s = _Script(raw, names, imps, exps)
        stmts = []
        try:
            while s.p < len(raw):
                e = s.expr()
                stmts.append(e)
                if e.op == "EndOfScript":
                    break
        except (struct.error, IndexError, UnicodeDecodeError) as e:
            raise KismetError("%s: %s: %s" % (on, type(e).__name__, e)) from None
        out[on] = stmts
    return out


# ---- looking at what was read

def walk(e):
    """Every expression in e (itself first), depth first."""
    if isinstance(e, Ex):
        yield e
        for v in e.__dict__.values():
            yield from walk(v)
    elif isinstance(e, (list, tuple)):
        for x in e:
            yield from walk(x)


def calls(stmts, fn):
    """Every call of a function named fn (any call kind) in the statements, in order."""
    return [e for e in walk(stmts) if hasattr(e, "fn") and hasattr(e, "args") and e.fn == fn]


def assigned(stmts, name):
    """The expressions assigned to a variable of this name (Let and its kinds), in order."""
    return [s.expr for s in walk(stmts) if s.op.startswith("Let") and hasattr(s, "var")
            and getattr(s.var, "name", None) == name]


def const(e):
    """The value of a literal expression (FloatConst, IntConst, IntZero ...), None for anything else."""
    if not isinstance(e, Ex):
        return None
    if e.op == "IntZero":
        return 0
    if e.op == "IntOne":
        return 1
    if e.op in ("True", "False"):
        return e.op == "True"
    if e.op in ("FloatConst", "IntConst", "ByteConst", "IntConstByte", "Int64Const", "UInt64Const", "VectorConst",
                "RotationConst", "NameConst", "StringConst", "UnicodeStringConst"):
        return e.value
    return None


def var_name(e):
    """The name of a variable expression (local, instance, out), None for anything else."""
    return e.name if isinstance(e, Ex) and e.op in _VARIABLES.values() else None
