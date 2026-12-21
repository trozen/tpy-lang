"""The refusals of a default that one `error_` case per shape would pin:
each part of a default judged as written (a call, an operator over values
or over constants that does not fold, a read that is not `Final`,
imported or not, an attribute of a value, a builtin conversion of a
value, a list, dict or set display), the type a default built at each
call has of its own, a class the module binds only after the def
(CPython raises NameError), and a function `default_factory`."""
import re

import pytest

from tpyc.parse.nodes import NON_CONSTANT_DEFAULT_MSG
from tpyc.thir.testutil import _assert_byte_identical, _compile, _entry

_HEAD = """\
from typing import ClassVar, Final
from enum import Enum
from tpy import StrView, ValueType, int32, int64


class V(ValueType):
    n: int32
    K: Final[int32] = 3

    def __init__(self, a: int32, b: int32) -> None:
        self.n = a + b


class E(Enum):
    A = 1
    B = 2


class Host:
    N: ClassVar[int32] = 4


def get() -> int32:
    return 1


K: Final = 5
greeting: Final = "hi"
step: int32 = 1
p: V = V(1, 2)
S: Final[StrView] = "hello"
BIG: Final[int64] = 3000000000


class L(ValueType):
    n: int32

    def __init__(self, ns: list[int32]) -> None:
        self.n = len(ns)


def count() -> int32:
    return 3


"""

_NOT_CONSTANT = r"must be a constant expression"
_TAIL = (r"; a default may only use constants, Final names and value-type "
         r"constructors of them; pass the value at each call")


@pytest.mark.parametrize("slot, default, why", [
    # a Final class constant read through a variable that is not Final
    ("int32", "p.K", r"reads 'p', which is not Final"),
    # a call in a constructor's argument
    ("V", "V(get(), 1)", r"calls 'get'"),
    # a call the compiler expands to a constant is still a call
    ("bool", "hasattr(V(1, 2), 'n')", r"calls 'hasattr'"),
    # a builtin conversion runs its argument's own dunder
    ("str", "str(V(1, 2))", r"calls 'str' on a value that is not a constant"),
    # ... and so does a conversion of a conversion or of a tuple
    ("int", "int(str(4))", r"calls 'int' on a value that is not a constant"),
    ("float", "float(str(4))",
     r"calls 'float' on a value that is not a constant"),
    ("str", "str(bytes(4))", r"calls 'str' on a value that is not a constant"),
    ("int", "int(str('abc'))",
     r"calls 'int' on a value that is not a constant"),
    ("str", "str((1, 2))", r"calls 'str' on a value that is not a constant"),
    ("bool", "bool((1, 2))",
     r"calls 'bool' on a value that is not a constant"),
    # an operator over a value computed at each call
    ("str", "str(4) + '?'", r"applies '\+' to a value that is not a constant"),
    # an attribute of a constant, and of a value built at each call
    ("int64", "E.A.value",
     r"reads attribute 'value' of 'E.A', which is not a constant"),
    ("int32", "V(9, 0).n",
     r"reads attribute 'n' of a value that is not a constant"),
    # a list display, a constructor's argument built at each call
    ("L", "L([4])", r"builds a list"),
    ("L", "L([] * count())", r"builds a list"),
    # a display in any operand
    ("bool", "False and bool({1: 2})", r"builds a dict"),
    ("bool", "True or bool({1})", r"builds a set"),
])
def test_part_refuses_the_default(slot: str, default: str, why: str) -> None:
    src = _HEAD + f"def f(x: {slot} = {default}) -> None:\n    pass\n"
    with pytest.raises(Exception, match=f"Default parameter value {why}{_TAIL}"):
        _compile(src)


def test_classvar_part_names_the_final_remedy() -> None:
    # a ClassVar in a constructor's argument
    src = _HEAD + "def f(x: V = V(Host.N, 1)) -> None:\n    pass\n"
    with pytest.raises(Exception, match=re.escape(
            "Default parameter value reads 'Host.N', a class variable; "
            "declare it 'N: Final = ...' to make it a constant, or pass "
            "the value at each call")):
        _compile(src)


@pytest.mark.parametrize("slot, default", [
    ("str", "str(4)"),
    ("int64", "int64(K)"),
    ("int32", "int32(K)"),
    ("V", "V(int32(K), -K)"),
    ("V", "V(2 + 3, int64(K))"),
    ("str", "__name__"),
])
def test_constant_part_is_admitted(slot: str, default: str) -> None:
    _compile(_HEAD + f"def f(x: {slot} = {default}) -> None:\n    pass\n")


def test_constructor_of_a_conversion_is_admitted() -> None:
    _compile(_HEAD + ("class W(ValueType):\n    s: str\n\n"
                      "    def __init__(self, s: str) -> None:\n"
                      "        self.s = s\n\n\n"
                      "def f(w: W = W(str(4))) -> None:\n    pass\n"))


def test_short_call_remedy_names_the_optional_once() -> None:
    # the remedy spells an Optional parameter's own type, no second `| None`
    src = _HEAD + ("class Q:\n    def __init__(self) -> None:\n        pass\n\n"
                   "    def __str__(self, n: V | None = V(2, 0)) -> str:\n"
                   "        return 'q'\n\n\n"
                   "def main() -> None:\n    print(Q())\n")
    with pytest.raises(Exception, match=(
            r"Parameter 'n' of 'Q.__str__' has a default computed at each "
            r"call .* or take 'n: V \| None = None' and compute it in the "
            r"body")):
        # checked where the short calls are emitted
        compiler, modules = _compile(src)
        compiler.generate_module_sources(_entry(modules))


def test_own_type_refuses_the_default() -> None:
    # a tuple built at each call whose own type holds a view, at a slot
    # that holds none
    src = _HEAD + ("def f(x: tuple[str, int32] = (S, int32(3))) -> None:\n"
                   "    pass\n")
    with pytest.raises(Exception, match=(
            f"{_NOT_CONSTANT}.*; 'tuple\\[StrView, int32\\]' holds a view, "
            f"a pointer or a callable")):
        _compile(src)


def test_nested_static_method_in_a_class_body_is_a_call() -> None:
    # `A.mk()` through a class the class body nests, as written there
    src = _HEAD + (
        "class Shell:\n"
        "    class A(ValueType):\n"
        "        n: int32\n\n"
        "        def __init__(self, n: int32) -> None:\n"
        "            self.n = n\n\n"
        "        @staticmethod\n"
        "        def mk() -> 'Shell.A':\n"
        "            return Shell.A(1)\n\n"
        "    def f(self, a: A = A.mk()) -> int32:\n"
        "        return a.n\n")
    with pytest.raises(Exception, match=f"Default parameter value calls "
                       f"'A.mk'{_TAIL}"):
        _compile(src)


def test_user_floordiv_by_zero_is_an_operator() -> None:
    # A user `__floordiv__` answers `// 0`: no built-in arithmetic raises,
    # and the operator over values is what refuses the default.
    src = _HEAD + (
        "class Q(ValueType):\n"
        "    n: int64\n\n"
        "    def __init__(self, n: int64) -> None:\n"
        "        self.n = n\n\n"
        "    def __floordiv__(self, o: int64) -> 'Q':\n"
        "        return Q(self.n + o)\n\n\n"
        "def f(q: Q = Q(1) // 0) -> int64:\n    return q.n\n")
    with pytest.raises(Exception, match=r"applies '//' to a value that is "
                       r"not a constant"):
        _compile(src)


def test_later_class_refuses_the_default() -> None:
    # its own class, named by a method's default
    src = _HEAD + (
        "class A(ValueType):\n    v: int64\n\n"
        "    def __init__(self, v: int64) -> None:\n        self.v = v\n\n"
        "    def m(self, d: 'A' = A(1)) -> int64:\n        return d.v\n")
    with pytest.raises(Exception, match=r"reads 'A'.*CPython raises NameError"):
        _compile(src)


@pytest.mark.parametrize("head, default", [
    ("from consts import limit", "limit"),
    ("import consts", "consts.limit"),
    # re-exported by a module that imports it by name
    ("import reexport", "reexport.limit"),
])
def test_imported_variable_read_refuses_the_default(
        tmp_path, head: str, default: str) -> None:
    (tmp_path / "consts.py").write_text(
        "from tpy import int32\n\nlimit: int32 = 4\n")
    (tmp_path / "reexport.py").write_text("from consts import limit\n")
    src = (f"{head}\nfrom tpy import int32\n\n\n"
           f"def f(x: int32 = {default}) -> None:\n    pass\n")
    with pytest.raises(Exception, match=(
            f"Default parameter value reads '{default}', which is not "
            f"Final{_TAIL}")):
        _compile(src, extra_lib_dirs=[tmp_path])


_HINT = ("Default parameter value applies '{op}' to constants, which a "
         "default does not compute; declare the value as a Final and use "
         "its name")


@pytest.mark.parametrize("slot, default, op", [
    # an operator over a Final that a Final initializer computes, in a
    # constructor's argument and as the whole default
    ("V", "V(K * 2, 1)", "*"),
    ("V", "V(K + 1, 1)", "+"),
    ("int64", "K * 2", "*"),
    ("bool", "S == 'hello'", "=="),
])
def test_unfolded_operator_points_at_a_final(slot: str, default: str,
                                             op: str) -> None:
    src = _HEAD + f"def f(x: {slot} = {default}) -> None:\n    pass\n"
    with pytest.raises(Exception, match=re.escape(_HINT.format(op=op))):
        _compile(src)


_DEFS = "from typing import Final\nfrom tpy import int32\n\nK: Final[int32] = 4\n"


def test_conversion_through_a_shortened_leaf_folds_in_a_nested_def(
        tmp_path) -> None:
    # `defs.K` filled as `K` (bound by the import) reads the Final where the
    # default is written, not the enclosing function's parameter `K`
    (tmp_path / "defs.py").write_text(_DEFS)
    _compile("from tpy import int32\nimport defs\nfrom defs import K\n\n\n"
             "def outer(K: int32) -> None:\n"
             "    def inner(x: int32 = int32(defs.K)) -> None:\n"
             "        print(x)\n"
             "    inner(0)\n", extra_lib_dirs=[tmp_path])


def test_operator_hint_judges_the_written_default(tmp_path) -> None:
    # `defs.K * 2` is no Final initializer, though its filled copy `K * 2`
    # would be one: no Final is recommended
    (tmp_path / "defs.py").write_text(_DEFS)
    src = ("from tpy import int32\nimport defs\nfrom defs import K\n\n\n"
           "def f(x: int32 = defs.K * 2) -> None:\n    pass\n")
    with pytest.raises(Exception, match=re.escape(
            NON_CONSTANT_DEFAULT_MSG)):
        _compile(src, extra_lib_dirs=[tmp_path])


@pytest.mark.parametrize("slot, default", [
    # an operator a Final initializer refuses too: no Final to point at
    ("str", "greeting + '?'"),
    ("int32", "V.K * 2"),
    # a number conversion whose constant does not fit
    ("V", "V(int32(BIG), 1)"),
    ("int32", "int32(BIG)"),
    # a conditional and a subscript have no constant value
    ("V", "V(1 if True else 2, 1)"),
    ("V", "V((1, 7)[1], 1)"),
])
def test_no_constant_refuses_the_default(slot: str, default: str) -> None:
    src = _HEAD + f"def f(x: {slot} = {default}) -> None:\n    pass\n"
    with pytest.raises(Exception, match=re.escape(NON_CONSTANT_DEFAULT_MSG)):
        _compile(src)


_FIELD_NOT_CONSTANT = (
    "Default field value must be a constant expression (literal, None, "
    "fixed-int constructor like int32(5), an enum member like Color.RED, "
    "or a Final[T] constant)")


@pytest.mark.parametrize("default", [
    # a number conversion whose constant does not fit
    "int32(BIG)",
    # an attribute of a computed value: the class constant is read off the
    # receiver's type, which would drop the call
    "-make().K",
    "V(1, 2).K",
])
def test_field_default_refused(default: str) -> None:
    src = _HEAD + ("def make() -> V:\n    return V(1, 2)\n\n\n"
                   f"class H:\n    n: int32 = {default}\n")
    with pytest.raises(Exception, match=re.escape(_FIELD_NOT_CONSTANT)):
        _compile(src)


def test_parameter_attribute_of_a_call_refused() -> None:
    src = _HEAD + ("def make() -> V:\n    return V(1, 2)\n\n\n"
                   "def f(x: int32 = -make().K) -> None:\n    pass\n")
    with pytest.raises(Exception, match=re.escape(
            "Default parameter value calls 'make'; a default may only use "
            "constants, Final names and value-type constructors of them; "
            "pass the value at each call")):
        _compile(src)


def test_function_factory_at_a_list_field_refused() -> None:
    src = ("from dataclasses import dataclass, field\n"
           "from tpy import int32\n\n\n"
           "def make() -> list[int32]:\n    return [1]\n\n\n"
           "@dataclass\nclass H:\n"
           "    xs: list[int32] = field(default_factory=make)\n")
    with pytest.raises(Exception, match=re.escape(
            "default_factory 'make' does not match field type "
            "'list[int32]'")):
        _compile(src)


def test_final_conditional_refused() -> None:
    src = ("from typing import Final\nfrom tpy import int32\n\n"
           "FLAG: Final = True\nA: Final[int32] = 1 if FLAG else 2\n")
    with pytest.raises(Exception, match=re.escape(
            "Final variable 'A' requires a compile-time constant "
            "initializer")):
        _compile(src)


def test_function_factory_refusal() -> None:
    # a function default_factory, as master refuses it (a class one is
    # admitted)
    src = ("from dataclasses import dataclass, field\n"
           "from tpy import int32\n\n\n"
           "def make_n() -> int32:\n    return 7\n\n\n"
           "@dataclass\nclass H:\n"
           "    n: int32 | None = field(default_factory=make_n)\n")
    with pytest.raises(Exception, match=re.escape(_FIELD_NOT_CONSTANT)):
        _compile(src)


def test_final_comparison_of_arithmetic_compiles() -> None:
    # a Final emits its comparison, not the folded value (`true`)
    hpp, cpp = _assert_byte_identical(
        "from typing import Final\n\nB: Final[bool] = (1 + 1) == 2\n")
    assert "inline constexpr bool B = (2 == 2);" in hpp + cpp
