"""What may be put in for a type parameter, held against what the compiler does with
it: the C++ printed for a function `def subject(x: T) -> T`, and which calls of
it, and in it, are accepted. The C++, type_params/main.hpp, is what the compiler
of `master` prints for type_params/main.py (`tpyc main.py -o out`)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

import shapes
from compiled import compiled
from tpy_lower import declarations
from tpy_thir import ParamKind

PRINTED = Path(__file__).parent / "type_params"
OF_CLASS = {**shapes.AGAIN, "own_sub_value": ("S: AnyValue", "T: S"),
            "again_sub_value": ("T: AnyValue", "T: Equatable")}
PRELUDE = shapes.PRELUDE + shapes.CALLED + """\
def as_value[V: ValueType](x: V) -> None:
    pass

def as_object[V: ReferenceType](x: V) -> None:
    pass

"""


@dataclass(frozen=True)
class Does:
    """`takes`: the classes an object of which may be given for `T`.
    `as_object`: whether the function may hand `x` to one that wants an object."""
    kind: ParamKind
    takes: tuple[str, ...]
    as_object: bool = False


BOTH = ("Object", "Number")
DOES = {
    "free": Does(ParamKind.ANY, BOTH),
    "value": Does(ParamKind.VALUE, ("Number",)),
    "object": Does(ParamKind.OBJECT, ("Object",), True),
    "sub_value": Does(ParamKind.ANY, BOTH),
    # The compiler takes a number here, which the body may rely on not to be.
    # THIR keeps to what the body relies on, and refuses the number.
    "sub_object": Does(ParamKind.OBJECT, BOTH, True),
    # Only values can be given, but C++ and the body are not told.
    "as_value": Does(ParamKind.ANY, ("Number",)),
    "as_object": Does(ParamKind.OBJECT, ("Object",), True),
    "own_value": Does(ParamKind.ANY, ("Number",)),
    "own_object": Does(ParamKind.OBJECT, ("Object",), True),
    "own_sub_value": Does(ParamKind.ANY, BOTH),
    "again_value": Does(ParamKind.VALUE, ("Number",)),
    # The class takes objects only, which its method is not told.
    "again_object": Does(ParamKind.OBJECT, ("Object",)),
    "again_free": Does(ParamKind.VALUE, ("Number",)),
    "again_sub_value": Does(ParamKind.ANY, BOTH),
}


def subject(kind: str, body: str = "pass") -> str:
    of_class, own = OF_CLASS.get(kind, ("", shapes.KINDS.get(kind, "")))
    s = ", s: S" if "S" in of_class + own else ""
    lines = [f"def subject_{kind}[{own}]({'self, ' if of_class else ''}x: T{s}) -> T:",
             f"    {body}", "    return x"]
    if of_class:
        lines = [f"class C_{kind}[{of_class}]:", "    def __init__(self) -> None:", "        pass",
                 *(f"    {line}" for line in lines)]
    return "\n".join(lines) + "\n"


def giving(kind: str, what: str) -> str:
    also = ", a" if "s: S" in subject(kind) else ""
    c, of = (f"c: C_{kind}[{what}], ", "c.") if kind in OF_CLASS else ("", "")
    return f"def give_{kind}_{what}({c}a: {what}) -> None:\n    r = {of}subject_{kind}(a{also})\n"


def body(kind: str) -> str:
    return "as_object(x)" if DOES[kind].as_object else "pass"


def accepted() -> str:
    """All that is accepted, in one program."""
    return PRELUDE + "\n".join(
        [*(subject(k, body(k)) for k in DOES),
         *(giving(k, what) for k, does in DOES.items() for what in does.takes)])


@dataclass(frozen=True)
class Printed:
    header: str
    kinds: dict[str, ParamKind]


@pytest.fixture(scope="module")
def printed() -> Printed:
    program = PRINTED / "main.py"
    assert program.read_text() == accepted(), "print main.hpp again for the changed program"
    with compiled(program) as modules:
        return Printed((PRINTED / "main.hpp").read_text(), {
            f.id.name.removeprefix("subject_"): p.kind for f in declarations(modules).functions
            if f.id.name.startswith("subject_") for p in f.type_params if p.name == "T"})


@pytest.mark.parametrize("kind", DOES)
def test_its_kind_is_what_cpp_is_told(printed: Printed, kind: str) -> None:
    [cpp] = re.findall(
        rf"^template<[^\n]*>\n(?:struct C_{kind} \{{.*?\n\}};|[^\n]* subject_{kind}\([^\n]*\);)",
        printed.header, re.DOTALL | re.MULTILINE)
    does, found = DOES[kind], printed.kinds[kind]
    assert found is does.kind
    only_values = re.search(r"::tpy::ValueType(<__tpy_tp_T>| __tpy_tp_T\b)", cpp) is not None
    assert (found is ParamKind.VALUE) == only_values
    # Where only the class says it, the result has the form for any type, which
    # is by value for a value.
    [form] = re.findall(rf"::tpy::(\w+)<__tpy_tp_T> subject_{kind}\(", cpp)
    assert form == "val_or_ref_t" or form == "storage_t" and only_values


@pytest.mark.parametrize("kind", DOES)
def test_its_kind_is_what_it_takes(kind: str) -> None:
    """What `takes` and `as_object` say is accepted in `printed`, and refused below."""
    does = DOES[kind]
    assert "Object" not in does.takes or does.kind is not ParamKind.VALUE
    assert (does.kind is ParamKind.OBJECT) == ("Number" not in does.takes or does.as_object)


def refused() -> Iterator[tuple[str, str]]:
    for kind, does in DOES.items():
        for what in BOTH:
            if what not in does.takes:
                yield f"{what} for {kind}", subject(kind) + giving(kind, what)
        if not does.as_object:
            yield f"{kind} as an object", subject(kind, "as_object(x)")


@pytest.mark.parametrize("source", [pytest.param(s, id=name) for name, s in refused()])
def test_the_rest_is_refused(source: str, tmp_path: Path) -> None:
    path = tmp_path / "main.py"
    path.write_text(PRELUDE + source)
    with pytest.raises(Exception, match="Cannot infer type arguments|does not satisfy|to satisfy"):
        with compiled(path):
            pass
