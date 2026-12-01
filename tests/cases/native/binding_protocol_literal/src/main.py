# A str / bytes literal at a binding's structural protocol parameter is
# handed as its TPy twin hands it -- the view over its static storage --
# at every spelling, so the binding sees Python's len, not the C++ array's.
from typing import Sized
from native_lib import (ext_len, ext_len_ro, ext_len_tpl, Reader, Bag, BagMut,
                        ViewReader, NamedBag, RwBag, EqBag, FreeBag)
from tpy import StrView, int32
from part_positions import main as positions_main


class BodyBag:
    def __init__(self) -> None:
        pass

    def __contains__(self, s: Sized) -> bool:
        return len(s) == 2


def body_len(s: Sized) -> int32:
    return len(s)


def main() -> None:
    r = Reader()
    b = Bag()
    bm = BagMut()
    sv = ViewReader()
    # free function, undecorated and @readonly
    print("free:", ext_len("xx"), ext_len_ro("xx"))  # tpyc: ok
    # method of a @native class, undecorated and @readonly
    print("method:", r.read_mut("xx"), r.read("xx"))  # tpyc: ok
    # membership, the operator and the explicit dunder
    print("in:", "xx" in b, b.__contains__("xx"), "xx" in bm)  # tpyc: ok
    # a renamed member and a `@readonly(False)` one, at every operator
    nb = NamedBag()
    rw = RwBag()
    print("in members:", "xx" in nb, "xx" not in nb, "xx" in rw)  # tpyc: ok
    # an operator dunder's literal operand, as the explicit call
    eb = EqBag()
    print("eq:", eb == "xx", eb != b"xx", eb.__eq__("xx"))  # tpyc: ok
    # a `@cpp_template` binding takes the literal as its `@native` twin
    print("template:", ext_len_tpl("xx"))  # tpyc: ok
    # a `str` / `StrView` name at the same slot keeps its own form
    s = "xyz"
    v: StrView = "ab"
    print("names:", ext_len(s), ext_len(v))  # tpyc: ok
    # subscript
    print("getitem:", r["xx"])  # tpyc: ok
    # a free-function (`function=True`) member, and `del` at a method and a
    # free-function deleter
    fb = FreeBag()
    print("free member:", "xx" in fb, "xx" not in fb)  # tpyc: ok
    del r["xx"]  # tpyc: ok
    del fb["xx"]  # tpyc: ok
    print("delitem:", r.n, fb.n)
    # the TPy twins take the literal in the same form
    print("twins:", body_len("xx"), "xx" in BodyBag())  # tpyc: ok
    # bytes and empty literals
    print("literals:", ext_len(b"xx"), ext_len(""), r.read(b""))  # tpyc: ok
    # a std::string_view parameter takes the literal as before
    print("view param:", sv.read("xx"))  # tpyc: ok
    positions_main()


main()
