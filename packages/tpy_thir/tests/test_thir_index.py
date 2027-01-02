"""What the declarations say together: whether a value may refer to something, and whether it is
expensive to copy."""

from __future__ import annotations

from dataclasses import replace

import pytest
from thir_samples import (
    ARRAY, I32, ITEM, ITERATOR, LIST, SPAN, STR, T, VIEWS, array_of, func, iterator_of, list_of,
    params, program,
)

from tpy_thir import (
    BigInt, Bool, Borrowed, BuiltinDecl, Bytes, Char, ClassDecl, ClassId, ClassType, FieldDecl,
    FixedInt, Float, FuncId, FunctionDecl, FunctionKind, Index, NativeClass, ParamDecl, Ref, Str,
    Type, TypeVar, Unit, check, expensive_to_copy, needed_first, view_can_change,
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


def test_the_objects_in_a_class_come_before_it() -> None:
    index = Index(program(classes=(
        cls("Two", main("One"), I32, main("Zero"), main("One")),
        cls("One", main("Zero"), list_of(main("Two")), Ref(main("Two")), main("Handle")),
        cls("Zero", STR), *CLASSES)))
    zero, one, two = (ClassId("main", x) for x in ("Zero", "One", "Two"))
    assert index.object_fields[two] == (("f0", one), ("f2", zero), ("f3", one))
    assert index.object_fields[one] == (("f0", zero),) and index.object_fields[zero] == ()
    own = [c for c in index.inner_first if c in (zero, one, two)]
    assert own == [zero, one, two] and len(set(index.inner_first)) == len(index.object_fields)


def test_what_runs_where_an_object_ends() -> None:
    def end(name: str) -> FunctionDecl:
        return FunctionDecl(FuncId("main", name, "__del__"), (ParamDecl("self", Ref(main(name))),),
                            Unit(), (), FunctionKind.METHOD, may_interrupt=False)

    one, three = end("One"), end("Three")
    index = Index(program(one, three, replace(one, id=FuncId("main", None, "__del__")), classes=(
        cls("One", STR), cls("Two", main("One"), I32, main("One")),
        cls("Three", main("Two"), main("Zero")), cls("Zero", Ref(main("One")), STR))))
    assert index.enders == {ClassId("main", "One"): one.id, ClassId("main", "Three"): three.id}
    # Its own first, and each once. What a reference refers to is no part of the object.
    assert [index.run_at_end(main(n)) for n in ("One", "Two", "Three", "Zero")] == [
        (one.id,), (one.id,), (three.id, one.id), ()]
    assert index.run_at_end(Ref(main("One"))) == index.run_at_end(I32) == ()


def test_what_is_not_looked_into_does_not_end_in_silence() -> None:
    end = FunctionDecl(FuncId("main", "One", "__del__"), (ParamDecl("self", Ref(main("One"))),),
                       Unit(), (), FunctionKind.METHOD, may_interrupt=False)
    held = main("Any", main("One"))
    classes = (cls("One", STR), cls("Any", T, of=("T",)), cls("Holds", held), cls("Outer", main("Holds")))
    index = Index(program(end, classes=classes))
    for t in (T, held, main("Holds"), main("Outer"), main("Outer"), list_of(main("One"))):
        with pytest.raises(TypeError, match="nothing says yet what runs where it ends"):
            index.run_at_end(t)
    # Where no class has a `__del__`, nothing can run.
    assert Index(program(classes=classes)).run_at_end(held) == ()


def test_what_needs_each_other_is_one_group() -> None:
    def groups(**needs: str) -> str:
        return " ".join("".join(g) + "!" * circle for g, circle in needed_first(needs))

    assert groups(a="", b="", c="") == "a b c"
    assert groups(a="cb", b="", c="b") == "b c a"
    # A group has the order of the keys, whatever way leads around; one outside needs it or not.
    assert groups(d="a", a="b", b="c", c="a", e="", f="ce") == "abc! d e f"
    # Two circles that share one are one; two that only lead to each other are not.
    assert groups(a="bc", b="a", c="a") == "abc!"
    assert groups(a="bc", b="a", c="d", d="c") == "cd! ab!"
    assert groups(a="a", b="a?") == "a! b"
    # No recursion, and each is met once.
    n = 50_000
    assert [g for g, _ in needed_first({k: [k + 1] for k in range(n)})] == [
        (k,) for k in reversed(range(n))]
    assert needed_first({k: [(k + 1) % n] for k in range(n)}) == [(tuple(range(n)), True)]


def test_the_classes_that_contain_themselves() -> None:
    index = Index(program(classes=(
        cls("Around", main("One")), cls("One", main("Two")), cls("Two", main("One")),
        cls("Own", main("Own")), cls("Zero", I32))))
    assert sorted(c.name for c in index.in_itself) == ["One", "Own", "Two"]
    own = ["One", "Two", "Around", "Own", "Zero"]
    assert [c.name for c in index.inner_first if c.name in own] == own


def test_each_class_is_looked_at_a_few_times_for_one_in_itself(
        monkeypatch: pytest.MonkeyPatch) -> None:
    class Counted(dict[ClassId, tuple[tuple[str, ClassId], ...]]):
        asked = 0

        def __getitem__(self, c: ClassId) -> tuple[tuple[str, ClassId], ...]:
            self.asked += 1
            return super().__getitem__(c)

        def get(self, c: ClassId, *_: object) -> tuple[tuple[str, ClassId], ...]:  # type: ignore
            return self[c]

    chain = program(classes=tuple(cls(f"C{k}", main(f"C{k + 1}")) for k in range(200))
                    + (cls("C200", I32),))
    index = Index(chain)
    counted = index.__dict__["object_fields"] = Counted(index.object_fields)
    assert index.in_itself == frozenset() and counted.asked <= 2 * len(counted)
    # The check asks for the parts of no class at all.
    monkeypatch.setattr(Index, "inside", None)
    assert check(chain) == ()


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


def _below(c: type[Type]) -> set[type[Type]]:
    return set(c.__subclasses__()).union(*map(_below, c.__subclasses__()))


def test_every_type_says_whether_it_is_expensive_to_copy() -> None:
    index = Index(program(classes=CLASSES))
    known = {BigInt(): True, Str(): True, Bytes(): True, FixedInt(32): False, Float(): False,
             Bool(): False, Char(): False, Unit(): False}
    # Which classes are is decided with them; a reference is no value.
    open_yet = (VIEW, TypeVar("T"), Ref(VIEW), Borrowed(TypeVar("T")))
    # A new type has to be named here, too, and says it itself: none takes it from another.
    assert {type(t) for t in (*known, *open_yet)} == _below(Type)
    assert {c for c in (Type, *_below(Type)) if "expensive_to_copy" in vars(c)} == set(
        map(type, known))
    assert {t: expensive_to_copy(index, t) for t in known} == known
    for t in open_yet:
        with pytest.raises(TypeError, match="nothing says yet"):
            expensive_to_copy(index, t)


def test_a_view_of_a_text_can_change_a_reference_cannot() -> None:
    known = {BigInt(): False, Str(): True, Bytes(): True}
    assert {c for c in (Type, *_below(Type)) if "view_can_change" in vars(c)} == set(
        map(type, known))
    assert {t: view_can_change(t) for t in known} == known
    with pytest.raises(TypeError, match="nothing says yet"):
        view_can_change(Bool())


def test_the_view_of_a_type() -> None:
    like = {n: ClassDecl(ClassId("main", n), (), NativeClass(like=Str())) for n in ("A", "B")}
    index = Index(program(classes=(like["A"], *VIEWS, like["B"])))
    assert {t: c.id.name for t, c in index.views.items()} == {
        Str(): "StrView", Bytes(): "BytesView"}


def test_the_methods_of_a_built_in_type_are_those_of_its_class() -> None:
    c = ClassId("main", "Whole")
    f = replace(func("f", ("self", BigInt())), id=FuncId("main", "Whole", "f"),
                kind=FunctionKind.METHOD)
    index = Index(program(f, builtins=(BuiltinDecl(c, BigInt()),)))
    assert (index.own_type(c), index.methods(BigInt(), "f"), index.methods(Str(), "f")) == (
        BigInt(), [f], [])


def test_what_an_output_writes_has_statements() -> None:
    """A function of the library has none, nor has what a protocol asks for."""
    f = func("f")
    asked = replace(f, id=FuncId(ITERATOR.module, ITERATOR.name, "asked"), body=None)
    written = Index(program(asked, f)).written
    assert f in written and asked not in written
    assert all(g.native is None for g in written)


def test_a_plain_class_is_one_of_the_program_with_one_kind_of_objects() -> None:
    value = replace(cls("Value", I32), value=True)
    index = Index(program(classes=(*CLASSES, value)))
    assert [c.id.name for c in (*CLASSES, value) if index.is_plain(c.id)] == [
        "Named", "Seen", "Outer", "Held", "Tree", "Odd", "Even"]
    assert not index.is_plain(ClassId("main", "Nobody"))
