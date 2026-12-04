"""SlotHint never carries a `_`: a holed annotation reaches expression
analysis as open type params (`SlotHint.open`), never as a hole."""

import pytest

from tpyc.sema.slot_hint import SlotHint, type_arg
from tpyc.typesys import INT32, TypeHole, TypeParamRef, make_list


def test_slot_hint_rejects_a_holed_type() -> None:
    with pytest.raises(AssertionError):
        SlotHint.declared(make_list(TypeHole(1)))


def test_open_hint_has_no_whole_type() -> None:
    hint = SlotHint.open(make_list(TypeParamRef("_#1")), frozenset({"_#1"}))
    assert hint is not None and hint.type is None and not hint.is_closed
    part = hint.map(type_arg(0))
    assert part is not None and part.type is None


def test_wholly_open_hint_is_no_hint() -> None:
    assert SlotHint.open(TypeParamRef("_#1"), frozenset({"_#1"})) is None


def test_closed_part_of_open_hint_types() -> None:
    shape = make_list(INT32)
    hint = SlotHint.open(shape, frozenset({"_#1"}))
    assert hint is not None and hint.type == shape
