"""The rules a program is checked by, and what a broken one is reported as."""

from __future__ import annotations

import struct
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from ..model.decls import ParamKind
from ..model.nodes import FuncId
from ..model.types import Bool, Bytes, BigInt, Char, FixedInt, Float, Str, Type, Unit

RULES: Mapping[str, str] = {
    "supported": "only forms that have rules here",
    "declared": "every name is an identifier, and declared once",
    "declaration": "the parts of a declaration agree with each other",
    "type": "a number has a width there is, and no number is a type",
    "type arguments": "as many as the declaration has type parameters, each of the kind that its "
                      "parameter is",
    "argument count": "a call passes every parameter, and nothing else",
    "argument type": "an argument has its parameter's type",
    "store": "a stored value has the type of the place",
    "final": "only the code of its module stores to a final global, at one place that is in no "
             "loop",
    "result": "a returned value has the result type",
    "condition": "a condition, and an operand of and / or, is a bool",
    "reference": "a Ref never stands where a value is due, nor a value where a Ref is",
    "pointee": "only a Ref is followed",
    "read": "an object, or what may be one, is moved or borrowed, never read",
    "readonly": "nothing is stored or moved through a readonly reference, nothing that exists is "
                "initialized through one, and none is given for a parameter that is declared with "
                "a protocol and may be changed",
    "copy": "only what is or may be an object is copied, if its class says it can be, and by "
            "its own __copy__ if it has one",
    "elements": "a Construct has exactly the fields of its class, or the elements of its Array",
    "literal": "the value of a literal is exactly one of its type",
    "start value": "what a field, a parameter or a variable starts with is worked out of "
                   "constants, and has its type; a variable may also read one that is not final, "
                   "but none leads back to itself; a class variable has one, of the names of a "
                   "module only what is final",
    "conversion": "between two numbers, from a bool to a number, or within text or bytes; checked "
                  "only for a whole number, and from an int to a float",
    "operation": "a known operation on numbers of one type, a comparison giving a bool, others a "
                 "number of that type, but / of whole ones a float, and shifts and powers any "
                 "number; with checks it can have",
    "choose": "both sides of a Choose have one type, but for one reference being readonly",
    "call": "a call gives what its function declares, or a readonly reference to it, which it is "
            "when anything on the way to it is readonly",
    "order": "a call says in which order its arguments run where that is not the order of the "
             "parameters, each of them once",
    "handed over": "of every argument whose parameter wants elements handed over it is said what "
                   "happens to them, and of no other",
    "new": "only a constructor makes a new object",
    "end": "a class has one __del__ at most, a method that takes a reference to the object and "
           "gives nothing; no call names it; and an object whose end runs one, its own or that of "
           "an object in it, is no value and cannot be copied but by a __copy__",
    "walk": "an __iter__ takes what is walked and a __next__ what that gives; the loop says what "
            "a step gives, and does with it what its local can",
    "jump": "break and continue stand in a loop, and nothing leaves a Block",
    "hidden": "a hidden local is stored exactly once; a flag is a bool, and stored",
    "numbers": "numbers are unique, none is negative, and all are there or none; "
               "a start value has none",
}

PARAM_KINDS = {ParamKind.ANY: "a type", ParamKind.VALUE: "a value type",
               ParamKind.OBJECT: "a class of objects", ParamKind.NUMBER: "a number"}


@dataclass(frozen=True)
class Problem:
    """`rule`: a key of `RULES`. `function` None: in no function, but a class
    or the like. `number` is
    that of the node, None in a function that has no numbers."""
    rule: str
    text: str
    function: FuncId | None = None
    number: int | None = None
    line: int | None = None


def repeated(names: Iterable[object]) -> list[object]:
    return [n for n, k in Counter(names).items() if k > 1]


def _is_float32(v: float) -> bool:
    try:
        [found] = struct.unpack("<f", struct.pack("<f", v))
    except OverflowError:
        return False
    return found == v or v != v


def is_one_of(value: object, t: Type) -> bool:
    """Whether a constant is one of the type, exactly."""
    if isinstance(t, Bool):
        return isinstance(value, bool)
    if isinstance(t, Unit):
        return value is None
    if isinstance(t, Str):
        return isinstance(value, str)
    if isinstance(t, Char):
        return isinstance(value, str) and len(value) == 1 and value.isascii()
    if isinstance(t, Bytes):
        return isinstance(value, bytes)
    if isinstance(t, Float):
        return isinstance(value, float) and (t.bits != 32 or _is_float32(value))
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    if isinstance(t, FixedInt) and t.bits < 1:
        return True  # reported as a type
    if isinstance(t, FixedInt):
        low = -(1 << t.bits - 1) if t.signed else 0
        return low <= value < low + (1 << t.bits)
    return isinstance(t, BigInt)
