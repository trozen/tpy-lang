# Bindings named through std, a template-id, a typedef, one C++ type bound
# twice with opposite operations, and a C++ class with a truth of its own
# beside the stub's, at every position where the class is known (all / any /
# filter(None) answer by the C++ type,
# BUGS.md#native-truth-erased-in-generics). A union of
# the two bindings of one C++ type is not built
# (BUGS.md#truth-test-lowering-shapes).
from typing import Any
from tpy import int32, Ptr, copy, take_ptr
from fixtures_std import (Text, IntBox, Aliased, DualOn, DualOff, Inner, Mixed,
                          word)


def text_row(f: Text, t: Text, o: Text | None, u: Text | int32,
        p: Ptr[Text], xs: list[Text]) -> None:
    a: Any = copy(f)
    k = 0
    for _ in filter(None, xs):
        k += 1
    print("std:", bool(f), bool(t), not f, 1 if t else 0, bool(f or t),
          bool(t and f), len([1 for x in xs if x]), bool(o), bool(u), bool(p),
          any(xs), all(xs), k, bool(a))


def intbox_row(f: IntBox, t: IntBox, o: IntBox | None, u: IntBox | int32,
        p: Ptr[IntBox], xs: list[IntBox]) -> None:
    a: Any = copy(f)
    k = 0
    for _ in filter(None, xs):
        k += 1
    print("template-id:", bool(f), bool(t), not f, 1 if t else 0, bool(f or t),
          bool(t and f), len([1 for x in xs if x]), bool(o), bool(u), bool(p),
          any(xs), all(xs), k, bool(a))


def aliased_row(f: Aliased, t: Aliased, o: Aliased | None, u: Aliased | int32,
        p: Ptr[Aliased], xs: list[Aliased]) -> None:
    a: Any = copy(f)
    k = 0
    for _ in filter(None, xs):
        k += 1
    print("typedef:", bool(f), bool(t), not f, 1 if t else 0, bool(f or t),
          bool(t and f), len([1 for x in xs if x]), bool(o), bool(u), bool(p),
          any(xs), all(xs), k, bool(a))


def dualon_row(f: DualOn, t: DualOn, o: DualOn | None,
        p: Ptr[DualOn], xs: list[DualOn]) -> None:
    a: Any = copy(f)
    k = 0
    for _ in filter(None, xs):
        k += 1
    print("two bindings, on:", bool(f), bool(t), not f, 1 if t else 0, bool(f or t),
          bool(t and f), len([1 for x in xs if x]), bool(o), bool(p),
          any(xs), all(xs), k, bool(a))


def dualoff_row(f: DualOff, t: DualOff, o: DualOff | None,
        p: Ptr[DualOff], xs: list[DualOff]) -> None:
    a: Any = copy(f)
    k = 0
    for _ in filter(None, xs):
        k += 1
    print("two bindings, off:", bool(f), bool(t), not f, 1 if t else 0, bool(f or t),
          bool(t and f), len([1 for x in xs if x]), bool(o), bool(p),
          any(xs), all(xs), k, bool(a))


def mixed_row(f: Mixed, t: Mixed, o: Mixed | None, u: Mixed | int32,
        p: Ptr[Mixed], xs: list[Mixed]) -> None:
    a: Any = copy(f)
    k = 0
    for _ in filter(None, xs):
        k += 1
    print("own C++ truth:", bool(f), bool(t), not f, 1 if t else 0, bool(f or t),
          bool(t and f), len([1 for x in xs if x]), bool(o), bool(u), bool(p),
          any(xs), all(xs), k, bool(a))


def main() -> None:
    text_f = word()
    text_xs: list[Text] = []
    text_xs.append(word())
    text_xs.append(Text())
    text_row(text_f, Text(), text_f, text_f, take_ptr(text_f), text_xs)
    print("  map(bool):", list(map(bool, text_xs)))  # tpyc: ok
    intbox_f = IntBox(False)
    intbox_xs = [IntBox(False), IntBox(True)]
    intbox_row(intbox_f, IntBox(True), intbox_f, intbox_f, take_ptr(intbox_f), intbox_xs)
    print("  map(bool):", list(map(bool, intbox_xs)))  # tpyc: ok
    aliased_f = Aliased(False)
    aliased_xs = [Aliased(False), Aliased(True)]
    aliased_row(aliased_f, Aliased(True), aliased_f, aliased_f, take_ptr(aliased_f), aliased_xs)
    print("  map(bool):", list(map(bool, aliased_xs)))  # tpyc: ok
    dualon_f = DualOn(False)
    dualon_xs = [DualOn(False), DualOn(True)]
    dualon_row(dualon_f, DualOn(True), dualon_f, take_ptr(dualon_f), dualon_xs)
    print("  map(bool):", list(map(bool, dualon_xs)))  # tpyc: ok
    dualoff_f = DualOff(True)
    dualoff_xs = [DualOff(True), DualOff(False)]
    dualoff_row(dualoff_f, DualOff(False), dualoff_f, take_ptr(dualoff_f), dualoff_xs)
    print("  map(bool):", list(map(bool, dualoff_xs)))  # tpyc: ok
    mixed_f = Mixed(False)
    mixed_xs = [Mixed(False), Mixed(True)]
    mixed_row(mixed_f, Mixed(True), mixed_f, mixed_f, take_ptr(mixed_f), mixed_xs)
    print("  map(bool):", list(map(bool, mixed_xs)))  # tpyc: ok
    # a class nested in another, never truth-tested, builds
    print("nested:", Inner(True).b)  # tpyc: ok
