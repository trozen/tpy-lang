"""The runtime's twin form of a type argument equals the compiler's.

The twin rule (docs/PRINCIPLES.md #10): `def g[T](x: T) -> T` instantiated
at `T = X` takes the forms the hand-written `def c(x: X) -> X` spells. The
compiler answers that per slot with `typesys.twin_form_cpp`, which asks the
signature renderers themselves; the runtime answers it with
`tpy::detail::lent<T>` on the tagged type argument the compiler emits. This
test holds the three together without a fourth copy of the rule:

- `twin_form_cpp` equals the concrete function's signature in the header
  tpyc generates, at every column x slot;
- `lent<S>` equals `twin_form_cpp` in one C++ translation unit of
  static_asserts (a type argument holding a Callable keeps the slot
  traits' forms);
- the slot traits read `lent` exactly for the families
  `typesys.SWITCHED_FAMILIES` lists, and each column's family is pinned.
"""

from __future__ import annotations

import re
import shutil
import subprocess

import pytest

from conftest import CPP_CONFIG, PROJECT_ROOT, RUNTIME_DIR
from tpyc import get_lib_dir
from tpyc.compilation_context import activate_compiler
from tpyc.compiler import Compiler
from tpyc.testing import needs_backend
from tpyc.typesys import (ArgPos, LentFamily, OwnType, ReadonlyType,
                          SWITCHED_FAMILIES, TupleType, TwinSlot, lent_family,
                          twin_form_cpp, type_arg_cpp, unwrap_ref_type)

# Each column is a type argument and the lent-form family it belongs to.
_F = LentFamily
COLUMNS: list[tuple[str, LentFamily]] = [
    ("Rec | None", _F.OPTIONAL_REFERENCE),
    ("list[int32] | None", _F.OPTIONAL_REFERENCE),
    ("Rec | Other", _F.REFERENCE_UNION),
    ("Rec | int32", _F.REFERENCE_UNION),
    ("Rec | Other | None", _F.REFERENCE_UNION),
    ("tuple[Rec, int32]", _F.REFERENCE_TUPLE),
    ("tuple[Own[Rec], int32]", _F.REFERENCE_TUPLE),
    ("tuple[Rec | Other, Rec | None]", _F.REFERENCE_TUPLE),
    ("tuple[tuple[Rec, int32], int32]", _F.REFERENCE_TUPLE),
    # A tuple whose `str` element the twin copies keeps the traits' form.
    ("tuple[Rec, str]", _F.OTHER),
    ("int32 | str", _F.OTHER),
    ("int32 | None", _F.OTHER),
    ("str | None", _F.OTHER),
    ("bytes | None", _F.OTHER),
    ("str", _F.OTHER),
    ("String", _F.OTHER),
    ("int", _F.OTHER),
    ("Rec", _F.OTHER),
    ("readonly[Rec]", _F.OTHER),
    ("Own[Rec]", _F.OTHER),
    ("VRec", _F.OTHER),
    ("list[int32]", _F.OTHER),
    ("int32", _F.OTHER),
    ("Any", _F.OTHER),
    ("Ptr[int32]", _F.OTHER),
    ("Ptr[Rec]", _F.OTHER),
    ("Tree", _F.OTHER),
    ("dict[str, Rec]", _F.OTHER),
    ("float", _F.OTHER),
    ("None", _F.OTHER),
    ("Callable[[], int32]", _F.OTHER),
    # An `int` element is a copy of its limbs in the twin's borrow tuple.
    ("tuple[Rec, int]", _F.OTHER),
    ("tuple[Rec, int32] | None", _F.OTHER),
    # An owned argument is never lent.
    ("Own[Rec | None]", _F.OTHER),
    ("Own[Rec | Other]", _F.OTHER),
    ("Own[tuple[Rec, int32]]", _F.OTHER),
    ("readonly[tuple[Own[Rec], Other]]", _F.REFERENCE_TUPLE),
    ("Ptr[Rec] | Other", _F.REFERENCE_UNION),
    # A Callable nested in a container keeps the slot traits' forms too.
    ("list[Callable[[], int32]] | None", _F.OTHER),
]

# Columns pinned by family only: a recursive alias renders its wrapper's
# name only inside codegen (`union_alias_names`), so the query asked here
# spells the expansion where the header spells the wrapper.
CODEGEN_RENDERED = {"Tree"}

# The slots of `lent` and the slot trait that spells each one today.
SLOTS: dict[TwinSlot, tuple[str, str]] = {
    TwinSlot.PARAM: ("param", "param_val_or_ref_t"),
    TwinSlot.READ_PARAM: ("cparam", "param_val_or_cref_t"),
    TwinSlot.RESULT: ("result", "val_or_ref_t"),
    TwinSlot.TUPLE_ELEMENT: ("elem", "val_or_ptr_t"),
}

# A type argument holding a Callable keeps the slot traits' lending forms,
# where the twin copies or takes a const reference. These are the cells
# where that differs from the twin.
CALLABLE_EXCEPTION = {
    ("Callable[[], int32]", TwinSlot.PARAM),
    ("Callable[[], int32]", TwinSlot.RESULT),
    ("Callable[[], int32]", TwinSlot.TUPLE_ELEMENT),
}

# Cells of an unswitched family where the slot trait's storage-form answer
# already is the twin's form.
UNSWITCHED_AGREE: set[tuple[str, TwinSlot]] = {
    # An owning tuple's result and element are the storage tuple itself.
    ("tuple[Own[Rec], int32]", TwinSlot.RESULT),
    ("tuple[Own[Rec], int32]", TwinSlot.TUPLE_ELEMENT),
}

PRELUDE = """from typing import Any, Callable
from tpy import Own, Ptr, String, ValueType, int32, readonly


class Rec:
    def __init__(self, n: int32) -> None:
        self.n = n


class Other:
    def __init__(self, n: int32) -> None:
        self.n = n


type Tree = int32 | list[Tree]


class VRec(ValueType):
    def __init__(self, n: int32) -> None:
        self.n = n

"""


def _program() -> str:
    src = PRELUDE
    for i, (x, _) in enumerate(COLUMNS):
        src += (f"def p{i}(x: {x}) -> int32:\n    return 0\n\n"
                f"def q{i}(x: readonly[{x}]) -> int32:\n    return 0\n\n"
                f"def r{i}() -> {x}:\n    raise ValueError()\n\n"
                f"def e{i}(x: tuple[{x}, int32]) -> int32:\n    return 0\n\n")
    return src + "def main() -> None:\n    pass\n\n\nmain()\n"


def _signature(hpp: str, name: str) -> tuple[str, str]:
    """(result, single parameter type) of `name`'s declaration."""
    m = re.search(r"^(.*?) " + name + r"\((.*?)\);", hpp, re.M)
    assert m is not None, f"no declaration of {name} in the header"
    ret, param = m.groups()
    return ret, param.rsplit(" ", 1)[0] if param else ""


def _tagged_arg(arg) -> str:
    """The type argument the runtime keys `lent` on. A tuple owning an
    element carries its mask (`part_own_arg`, `const` at `readonly[...]`);
    no compiler path spells that tag yet, so the test does."""
    bare = unwrap_ref_type(arg)
    const = isinstance(bare, ReadonlyType)
    if const:
        bare = unwrap_ref_type(bare.wrapped)
    if isinstance(bare, TupleType) and any(isinstance(e, OwnType)
                                           for e in bare.element_types):
        tup = type_arg_cpp(bare, ArgPos.FUNCTION, lambda t: t.to_cpp())
        mask = ", ".join("1" if isinstance(e, OwnType) else "0"
                         for e in bare.element_types)
        tag = f"::tpy::part_own_arg<{tup}, {mask}>"
        return f"const {tag}" if const else tag
    return type_arg_cpp(arg, ArgPos.FUNCTION, lambda t: t.to_cpp())


@pytest.fixture(scope="module")
def columns(tmp_path_factory) -> dict:
    """Per column, its argument, the tagged and the emitted type argument
    spellings, family and twin forms."""
    work = tmp_path_factory.mktemp("form_parity")
    (work / "m.py").write_text(_program())
    compiler = Compiler(work / "m.py", lib_dirs=[get_lib_dir() / "tpy"])
    modules = compiler.compile()
    entry = next(m for m in modules if m.is_entry_point)
    fns = {f.name: f for f in entry.ast.functions}
    cols = []
    with activate_compiler(compiler):
        for i, (x, family) in enumerate(COLUMNS):
            arg = unwrap_ref_type(fns[f"p{i}"].params[0][1])
            cols.append({
                "x": x, "i": i, "family": family,
                "measured_family": lent_family(arg),
                "tagged": _tagged_arg(arg),
                "emitted": type_arg_cpp(arg, ArgPos.FUNCTION, lambda t: t.to_cpp()),
                "twin": {s: twin_form_cpp(arg, s) for s in TwinSlot},
            })
    return {"work": work, "cols": cols}


@pytest.fixture(scope="module")
def measured(columns) -> dict:
    """`columns` and the generated header."""
    work = columns["work"]
    gen = subprocess.run(["uv", "run", "--project", str(PROJECT_ROOT), "tpyc",
                          "m.py", "-o", "out"], cwd=work,
                         capture_output=True, text=True)
    assert gen.returncode == 0, gen.stdout + gen.stderr
    return {**columns, "hpp": (work / "out" / "include" / "m.hpp").read_text()}


@needs_backend
def test_twin_form_query_prints_the_signature(measured) -> None:
    """`twin_form_cpp` is what the concrete twin's declaration prints."""
    hpp = measured["hpp"]
    bad = []
    for c in measured["cols"]:
        if c["x"] in CODEGEN_RENDERED:
            continue
        i, twin = c["i"], c["twin"]
        _, par = _signature(hpp, f"p{i}")
        _, rpar = _signature(hpp, f"q{i}")
        ret, _ = _signature(hpp, f"r{i}")
        _, tpar = _signature(hpp, f"e{i}")
        elem = re.fullmatch(r"(?:const )?std::tuple<(.*), int32_t>(?:&|&&)", tpar)
        got = {TwinSlot.PARAM: par, TwinSlot.READ_PARAM: rpar,
               TwinSlot.RESULT: ret,
               TwinSlot.TUPLE_ELEMENT: elem.group(1) if elem else tpar}
        for slot in TwinSlot:
            if twin[slot] != got[slot]:
                bad.append(f"{c['x']} {slot.value}: query {twin[slot]!r}, "
                           f"signature {got[slot]!r}")
    assert not bad, "\n".join(bad)


def test_lent_family_classifier(columns) -> None:
    bad = [f"{c['x']}: {c['measured_family'].value}, pinned {c['family'].value}"
           for c in columns["cols"] if c["measured_family"] is not c["family"]]
    assert not bad, "\n".join(bad)
    assert LentFamily.OTHER not in SWITCHED_FAMILIES
    covered = {c["family"] for c in columns["cols"]}
    assert set(LentFamily) <= covered, "a family without a column"


_TU = """#include "m.hpp"
#include <type_traits>
using namespace tpyapp::m;
using ::tpy::detail::lent;
template<class A, class B> inline constexpr bool same = std::is_same_v<A, B>;
{body}
int main() {{ return 0; }}
"""


def _cell(cond: str, what: str) -> str:
    return f'static_assert({cond}, "{what}");'


@needs_backend
def test_runtime_lent_equals_twin_form(measured) -> None:
    """`lent<S>` at every column x slot is the twin's form; the slot traits
    read it exactly for the switched families."""
    if shutil.which(CPP_CONFIG.compiler[0]) is None:
        pytest.skip(f"no C++ toolchain ({CPP_CONFIG.compiler[0]} not found)")
    lines = []
    for c in measured["cols"]:
        i, x = c["i"], c["x"]
        if x in CODEGEN_RENDERED:
            continue
        lines.append(f"using S{i} = {c['tagged']};")
        lines.append(f"using M{i} = {c['emitted']};")
        for slot, (member, trait) in SLOTS.items():
            lent_t = f"typename lent<S{i}>::{member}"
            where = f"{x} {slot.value}"
            if (x, slot) in CALLABLE_EXCEPTION:
                lines.append(_cell(f"!same<{lent_t}, {c['twin'][slot]}>",
                                   f"{where}: lent now equals the twin, drop the exception"))
            if "Callable" in x:
                lines.append(_cell(f"same<{lent_t}, ::tpy::{trait}<S{i}>>",
                                   f"{where}: a Callable keeps the slot trait's form"))
            else:
                lines.append(_cell(f"same<{lent_t}, {c['twin'][slot]}>",
                                   f"{where}: lent differs from the twin"))
            if c["family"] in SWITCHED_FAMILIES:
                lines.append(_cell(f"same<::tpy::{trait}<M{i}>, {lent_t}>",
                                   f"{where}: switched family, trait does not read lent"))
        if c["family"] is not LentFamily.OTHER and c["family"] not in SWITCHED_FAMILIES:
            # Each slot trait on its own: one that already agrees with the
            # twin at a column is listed, so a trait switching early shows.
            for slot, (member, trait) in SLOTS.items():
                if (x, slot) in UNSWITCHED_AGREE:
                    lines.append(_cell(
                        f"same<::tpy::{trait}<M{i}>, typename lent<S{i}>::{member}>",
                        f"{x} {slot.value}: listed as agreeing, but {trait} differs from lent"))
                    continue
                lines.append(_cell(
                    f"!same<::tpy::{trait}<M{i}>, typename lent<S{i}>::{member}>",
                    f"{x} {slot.value}: unswitched family, but {trait} reads lent"))
    work = measured["work"]
    tu = work / "parity.cpp"
    tu.write_text(_TU.format(body="\n".join(lines)))
    # A plain object compile, not -fsyntax-only: zig's driver fails that with
    # FileNotFound looking for the output it was never asked to write.
    build = subprocess.run(
        [*CPP_CONFIG.compiler, f"-std={CPP_CONFIG.std}",
         "-I", str(RUNTIME_DIR), "-I", str(work / "out" / "include"),
         "-c", str(tu), "-o", str(work / "parity.o")],
        capture_output=True, text=True)
    if build.returncode != 0:
        failed = sorted(set(re.findall(r'static assertion failed: (.*)', build.stderr)))
        pytest.fail("\n".join(failed) if failed else build.stderr[-4000:],
                    pytrace=False)
