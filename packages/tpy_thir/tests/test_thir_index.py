"""What the declarations say together: whether a value may refer to something."""

from __future__ import annotations

import pytest
from thir_samples import (
    ARRAY, I32, ITEM, LIST, SPAN, STR, T, array_of, iterator_of, list_of, params, program,
)

from tpy_thir import (
    Borrowed, ClassDecl, ClassId, ClassType, FieldDecl, Index, NativeClass, Ref, Type, TypeVar,
    check,
)


def main(name: str, *args: Type) -> ClassType:
    return ClassType(ClassId("main", name), args)


def cls(name: str, *fields: Type, of: tuple[str, ...] = ()) -> ClassDecl:
    return ClassDecl(ClassId("main", name), params(*of),
                     tuple(FieldDecl(f"f{k}", t) for k, t in enumerate(fields)))


VIEW = main("View")
KEY, ITEMS = TypeVar("K"), TypeVar("V")
CLASSES = (
    ClassDecl(VIEW.id, (), NativeClass(carries_ref=True), value=True),
    ClassDecl(ClassId("main", "Handle"), (), NativeClass()),
    cls("Named", STR, I32),
    cls("Seen", VIEW),
    cls("Outer", main("Seen")),
    cls("Held", Ref(ClassType(ITEM))),
    # Those that hold themselves, or each other, directly or in a container.
    cls("Tree", list_of(main("Tree")), I32),
    cls("Odd", list_of(main("Even"))),
    cls("Even", list_of(main("Odd")), VIEW),
    cls("Pair", KEY, I32, of=("K", "V")),  # nothing of a V
    cls("Nested", main("Pair", list_of(T), VIEW), of=("T",)),
    cls("Growing", T, list_of(main("Growing", list_of(T))), of=("T",)),
)
INDEX = Index(program(classes=CLASSES))


def test_the_classes_are_right() -> None:
    assert check(INDEX.program) == ()


@pytest.mark.parametrize("t", [
    I32, STR, ClassType(ITEM), list_of(STR), list_of(list_of(I32)), array_of(I32, 3),
    main("Handle"), main("Named"), main("Tree"), main("Pair", I32, VIEW), main("Nested", STR),
    main("Growing", I32),
], ids=repr)
def test_it_owns_all_it_holds(t: Type) -> None:
    assert not INDEX.may_refer(t)


@pytest.mark.parametrize("t", [
    Ref(ClassType(ITEM)), Borrowed(T), VIEW, list_of(VIEW), list_of(Ref(ClassType(ITEM))),
    array_of(VIEW, 2), ClassType(SPAN, (I32,)), main("Seen"), main("Outer"), main("Held"),
    main("Odd"), main("Even"), main("Pair", VIEW, I32), main("Nested", VIEW),
    main("Growing", VIEW), T, list_of(T), iterator_of(I32), ClassType(LIST, (iterator_of(I32),)),
], ids=repr)
def test_it_may_refer_to_what_it_does_not_own(t: Type) -> None:
    assert INDEX.may_refer(t)


def test_an_array_of_any_length() -> None:
    any_length = ClassType(ARRAY, (I32, TypeVar("N")))
    assert not INDEX.may_refer(any_length)
    assert INDEX.element(any_length) == INDEX.element(array_of(I32, 3)) == I32


def test_the_order_of_the_classes_says_nothing() -> None:
    back = Index(program(classes=CLASSES[::-1]))
    for c in CLASSES:
        t = ClassType(c.id, tuple(I32 for _ in c.type_params))
        assert back.may_refer(t) == INDEX.may_refer(t)
