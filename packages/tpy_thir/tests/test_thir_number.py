"""Numbering: every value and statement, in evaluation order."""

from __future__ import annotations

from dataclasses import replace

import pytest
from thir_samples import I32, SAMPLES, STR, main, num, read, text

from tpy_thir import (
    Block, Bool, Choose, Literal, Local, LocalDecl, Stmt, Store, Value, While, number, walk,
)


@pytest.mark.parametrize("name", SAMPLES)
def test_every_value_and_statement_once(name: str) -> None:
    f = number(SAMPLES[name])
    found = [x.number for x in walk(f.statements) if isinstance(x, (Value, Stmt))]
    assert found == list(range(len(found)))
    assert f == SAMPLES[name]


def test_operands_then_the_node_then_what_it_decides_about() -> None:
    f = number(main(While(Literal(True, Bool()), (Store(Local("x"), num(1)),))))
    (loop,) = f.statements
    assert isinstance(loop, While)
    (store,) = loop.body
    assert isinstance(store, Store)
    assert [loop.cond.number, loop.number, store.value.number, store.number] == [0, 1, 2, 3]


def test_statements_of_a_block_before_its_value() -> None:
    f = number(main(Store(Local("x"), Block((Store(Local("y"), num(1)),), read("y")))))
    (outer,) = f.statements
    assert isinstance(outer, Store) and isinstance(outer.value, Block)
    block = outer.value
    assert [block.body[0].number, block.value.number, block.number, outer.number] == [1, 2, 3, 4]


def test_one_node_in_two_places_gets_two_numbers() -> None:
    one = text("a")
    f = number(main(Store(Local("x"), Choose(Literal(True, Bool()), one, one)),
                    locals=(LocalDecl("x", STR),)))
    (store,) = f.statements
    assert isinstance(store, Store) and isinstance(store.value, Choose)
    assert (store.value.a.number, store.value.b.number) == (1, 2)


def test_lines_by_number() -> None:
    value = num(1)
    stmt = Store(Local("x"), value)
    f = number(main(stmt, locals=(LocalDecl("x", I32),)), lambda x: 8 if x is stmt else None)
    assert f.lines == {1: 8}


def test_only_once() -> None:
    with pytest.raises(ValueError, match="numbered already"):
        number(number(SAMPLES["numbers"]))


def test_the_lines_that_are_there_stay() -> None:
    f = replace(main(Store(Local("x"), num(1))), lines={0: 7})
    assert number(f).lines == {0: 7}
