"""How the names of a program are written in C++."""

import re
from itertools import product

import pytest

from .cpp_names import cpp_module_path, escape_cpp_name, qualified_cpp_name


@pytest.mark.parametrize("name, cpp", [
    ("count", "count"), ("MAX_SIZE", "MAX_SIZE"), ("MOD_A", "MOD_A"), ("CPU_A", "CPU_A"),
    ("_x", "_x"), ("py_x", "py_x"), ("x_", "x_"), ("std", "std"), ("_", "_"),
    ("NDEBUG", "NDEBUG_"), ("new", "new_"), ("int32_t", "int32_t_"), ("errno", "errno_"), ("EOF", "EOF_"),
    ("SYS_x", "SYS_x_"), ("MOD_NANO", "MOD_NANO_"),
    ("_CACHE", "py_CACHE"), ("_SIZE_T", "py_SIZE_T"), ("__x", "py__x"), ("__LINE__", "py__LINE__"),
    ("__tpy_init", "py__tpy_init"),
    # What another name could have been made into is moved on.
    ("new_", "new__"), ("EOF_", "EOF__"), ("SYS_x_", "SYS_x__"),
    ("py_CACHE", "pypy_CACHE"), ("pypy__x", "pypypy__x"),
])
def test_a_name_in_cpp(name: str, cpp: str) -> None:
    assert escape_cpp_name(name) == cpp


def test_names_that_differ_stay_different() -> None:
    for spell in (escape_cpp_name, cpp_module_path):
        names = {a + b + c for a, b, c in product(
            ("", "_", "__", "py", "py_", "pypy", "pypy_"),
            ("", "EOF", "new", "X", "x", "SYS_a", "SYS", "std", "tpy"), ("", "_", "__", "___"))}
        names.discard("")
        found = {spell(n) for n in names}
        assert len(found) == len(names)
        # None is a name that C++ keeps, and none is one of the generated code's own.
        assert not [f for f in found if re.match("_[A-Z_]", f)]


def test_the_name_of_a_module() -> None:
    assert cpp_module_path("a.errno._X.new_") == "a::errno_::py_X::new__"
    assert cpp_module_path("std.tpy.std_") == "std_::tpy_::std__"
    assert qualified_cpp_name("errno", "_A.EOF") == "::tpyapp::errno_::py_A::EOF_"
