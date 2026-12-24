"""The union member form query: whether a type renders its union in the
borrow form (`union_borrow_form`) and whether a holder of it holds a member
by pointer (`UnionType.member_is_pointer`). Every member of a union holding
a reference type is a pointer at a borrow holder (the sibling rule), so a
per-member answer changing is a visible change here."""

from types import SimpleNamespace

from . import typesys
from .typesys import (RenderEnv,
    INT32, NONE, STR, NominalType, OptionalType, OwnType, ReadonlyType,
    TupleType, TypeParamRef, UnionType, union_borrow_form,
)

PET = NominalType("Pet")
PET_INT = UnionType((PET, INT32))
PET_INT_NONE = UnionType((NONE, PET, INT32))
INT_STR = UnionType((INT32, STR))
T_INT = UnionType((TypeParamRef("T"), INT32))
WALK_SWIM = UnionType((NominalType("Walk", is_protocol=True),
                       NominalType("Swim", is_protocol=True)))
TREE = UnionType((INT32, NominalType("list", type_args=(PET,))))


def _pointers(u: UnionType, borrow: bool) -> tuple[bool, ...]:
    return tuple(u.member_is_pointer(borrow, m) for m in u.members)


def test_member_form_by_type():
    # A storage-form tuple's union element (`Own[tuple[Pet | int32, ..]]`)
    # keeps a type-level row: no read of it lowers
    # (BUGS.md#own-union-leaf-tuple-param-read-rejects).
    assert _pointers(PET_INT, False) == (False, False)
    # A None member is `std::monostate` in both forms.
    assert _pointers(PET_INT_NONE, True) == (False, True, True)
    assert _pointers(PET_INT_NONE, False) == (False, False, False)
    # A value union holds no member by pointer even when asked for the
    # borrow form directly.
    assert _pointers(INT_STR, True) == (False, False)
    assert _pointers(INT_STR, False) == (False, False)


def test_borrow_form_of_each_union_shape():
    assert union_borrow_form(PET_INT) == PET_INT
    assert union_borrow_form(ReadonlyType(PET_INT)) == PET_INT
    assert union_borrow_form(PET_INT_NONE) == PET_INT_NONE
    assert union_borrow_form(T_INT) == T_INT
    # An owned union is the storage form; a value union has one form.
    assert union_borrow_form(OwnType(PET_INT)) is None
    assert union_borrow_form(INT_STR) is None
    # `Optional[Pet | int32]` is an Optional, not a union with a None member.
    assert union_borrow_form(OptionalType(PET_INT)) is None
    assert union_borrow_form(TupleType((PET_INT, INT32))) is None
    # A structural protocol union is answered as any reference union is;
    # its readers (one template parameter) stay outside the query.
    assert union_borrow_form(WALK_SWIM) == WALK_SWIM


def test_recursive_alias_wrapper_holds_no_member_by_pointer(monkeypatch):
    fake = SimpleNamespace(union_wrapper_index={TREE.members: object()},
                           render_env=RenderEnv.EMPTY, union_display_names={})
    monkeypatch.setattr(typesys, "get_current_compiler", lambda: fake)
    assert TREE.needs_wrapper()
    assert union_borrow_form(TREE) is None
    assert _pointers(TREE, True) == (False, False)
    assert _pointers(TREE, False) == (False, False)


def test_borrow_renders_follow_the_member_answers():
    assert PET_INT.to_cpp_ptr_variant() == "::tpy::Union<Pet*, int32_t*>"
    assert PET_INT_NONE.to_cpp_const_ptr_variant() == (
        "::tpy::Union<std::monostate, const Pet*, const int32_t*>")
