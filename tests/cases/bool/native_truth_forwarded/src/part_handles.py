# Opaque handles bound in another module -- an incomplete struct and a typedef
# of one -- whose stubs declare no truth dunder: a pointer to one is true when
# non-null, never dereferenced, at the concrete filter(None) and bool().
# Then C++ classes the runtime's test must not misread, and the C++ `size()`
# a TPy class's `__len__` gives C++ callers.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import char, int32, Ptr
from tpy.extern import cpp_template, native
from fixtures_std import Opaque2, HandleT, mk_handle, mk_typedef


@native
class VoidFreeHost:
    pass


@native
class ValueNamedHost:
    pass


@native
class VariantNamedHost:
    pass


class FloatLen:
    # not an integer: CPython's truth test of it raises, which the warning says
    def __len__(self) -> float:  # tpyc: warning(/returns 'float', not an integer/)
        return 3.0


class CharLen:
    # a char result converts to C++'s size_t as well
    def __len__(self) -> char:  # tpyc: warning(/returns 'char', not an integer/)
        return char("A")


@cpp_template("static_cast<int32_t>(({0}).size())")
def cpp_size(x: FloatLen) -> int32: ...


@cpp_template("static_cast<int32_t>(({0}).size())")
def cpp_char_size(x: CharLen) -> int32: ...


def count(p: Ptr[Opaque2], q: Ptr[Opaque2]) -> int32:
    ps: list[Ptr[Opaque2]] = []
    ps.append(p)
    ps.append(q)
    k = 0
    for _ in filter(None, ps):
        k += 1
    return k


def count_typedef(p: Ptr[HandleT]) -> int32:
    ps: list[Ptr[HandleT]] = []
    ps.append(p)
    k = 0
    for _ in filter(None, ps):
        k += 1
    return k


def main() -> None:
    h = mk_handle()
    print("opaque handle:", bool(h), count(h, None), count_typedef(mk_typedef()))  # tpyc: ok
    # a void free `__bool__` is no truth: the class has none, so True
    # (list() copies the filtered hosts out, which the warning names)
    vs = [VoidFreeHost()]
    print("void free __bool__:", len(list(filter(None, vs))))  # tpyc: warning(/copies VoidFreeHost elements/)
    # a C++ class with a wrapper's member names: its own `operator bool`
    # (the same copy out of the filter)
    ws = [ValueNamedHost()]
    print("wrapper-named host:", len(list(filter(None, ws))))  # tpyc: warning(/copies ValueNamedHost elements/)
    # the same names over a plain std::variant: still the class's own truth
    xs = [VariantNamedHost()]
    print("variant-named host:", len(list(filter(None, xs))))  # tpyc: warning(/copies VariantNamedHost elements/)
    # a `__len__ -> float` still gives C++ its `size()` (a truth test of
    # FloatLen raises TypeError, as CPython's does; warned at the def)
    print("float __len__ size():", cpp_size(FloatLen()))  # tpyc: ok
    print("char __len__ size():", cpp_char_size(CharLen()))  # tpyc: ok
