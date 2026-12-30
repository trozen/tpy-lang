"""Pin FunctionLinkage to a single enum class.

A second `FunctionLinkage` definition makes a `FunctionInfo.linkage`
member from one class never match `linkage in (OtherClass.NATIVE, ...)`,
so the linkage predicates (is_binding / is_native / is_native_c /
is_extern_c) silently read False for methods. The
predicates must hold for a method's FunctionInfo built through the real
parse->registration path, not just for a synthetic construct.
"""
from __future__ import annotations

import pytest

from tpyc import get_lib_dir
from tpyc.typesys import FunctionLinkage as TypesysLinkage
from tpyc.parse.nodes import FunctionLinkage as NodesLinkage
from tpyc.diagnostics import SemanticError
from tpyc.compiler import Compiler
from tpyc.typesys import UINT64, TypeParamRef, is_binding


def test_function_linkage_is_a_single_class() -> None:
    assert TypesysLinkage is NodesLinkage


def test_native_method_registers_as_native() -> None:
    # Exercises registration's method-FunctionInfo construction (the site
    # that assigns method.linkage): a registered @native method must report
    # the linkage predicates correctly, not just a hand-built FunctionInfo.
    src = (
        "from tpy.extern import native\n"
        "from tpy import int32\n"
        "@native\n"
        "class Cell:\n"
        "    n: int32\n"
        "@native\n"
        "class Box:\n"
        "    @native('get')\n"
        "    def get(self) -> Cell: ...\n"
    )
    mods = Compiler.from_source(src).compile()
    fi = mods[0].analyzer.registry.get_record("Box").get_method("get")
    assert fi.is_method
    assert fi.is_native
    assert is_binding(fi)


_WIDE = (
    "from tpy.extern import native\n"
    "from tpy import int32, uint64\n"
    "@native('count', cpp_return_type={0})\n"
    "def count() -> int32: ...\n"
    "@native\n"
    "class Box:\n"
    "    @native('size', cpp_return_type={1})\n"
    "    def size(self) -> int32: ...\n")


def _wide(*names: str) -> Compiler:
    return Compiler.from_source(_WIDE.format(*names), lib_dirs=[get_lib_dir() / "tpy"])


def test_the_type_a_binding_returns_in_cpp_is_resolved() -> None:
    entry = next(m for m in _wide("uint64", "uint64").compile() if m.is_entry_point)
    registry = entry.analyzer.registry
    [count] = registry.get_function("count")
    size = registry.get_record("Box").get_method("size")
    assert (count.native_cpp_return_type, size.native_cpp_return_type) == (UINT64, UINT64)


@pytest.mark.parametrize("names, line", [(("Wide", "uint64"), 4), (("uint64", "Wide"), 8)])
def test_an_unknown_type_a_binding_returns_in_cpp_is_refused(
        names: tuple[str, str], line: int) -> None:
    with pytest.raises(SemanticError, match="Unknown type: Wide") as refused:
        _wide(*names).compile()
    assert refused.value.loc.line == line


_OWN = (
    "from tpy.extern import native\n"
    "from tpy import int32, uint64\n"
    "@native('std::vector')\n"
    "class Vec[T]:\n"
    "    @native('front', cpp_return_type=T)\n"
    "    def first(self) -> int32: ...\n"
    "    @native('get', cpp_return_type={0})\n"
    "    def get[U](self, x: U) -> int32: ...\n"
    "@native('count', cpp_return_type={1})\n"
    "def count[U](x: U) -> int32: ...\n")


def _own(*names: str) -> Compiler:
    return Compiler.from_source(_OWN.format(*names), lib_dirs=[get_lib_dir() / "tpy"])


def test_a_binding_returns_its_classes_type_parameter_in_cpp() -> None:
    entry = next(m for m in _own("T", "uint64").compile() if m.is_entry_point)
    ops = entry.analyzer.type_ops
    record = entry.analyzer.registry.get_record("Vec")
    for name in ("first", "get"):
        method = record.get_method(name)
        assert method.native_cpp_return_type == TypeParamRef("T")
        view = ops.substitute_method_type_params(method, {"T": UINT64})
        assert view.native_cpp_return_type == UINT64


@pytest.mark.parametrize("names, line", [(("U", "uint64"), 8), (("T", "U"), 10)])
def test_a_decorator_sees_no_type_parameter_of_its_def(
        names: tuple[str, str], line: int) -> None:
    # CPython raises NameError.
    with pytest.raises(SemanticError, match="Unknown type: U") as refused:
        _own(*names).compile()
    assert refused.value.loc.line == line
