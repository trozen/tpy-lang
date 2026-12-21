"""The signature speller's position tables (`tpyc/thir/emit_signature.py`):
every position a parameter is declared at has exactly one arm, and every
position a result is declared at has one too. What an arm spells is
pinned by the snapshot cases, never here."""

from __future__ import annotations

from tpyc.thir.emit_signature import (
    DEDUCED_CAPTURES, MOVED_IN_CAPTURES, PARAM_POSITIONS, RESULT_POSITIONS,
)
from tpyc.thir.signature import Position


# How a lambda declares a parameter by the call it answers.
LAMBDA_PARAMETERS = {Position.LAMBDA_ELEMENT, Position.LAMBDA_CALLABLE}


def test_every_position_declares_parameters() -> None:
    assert set(PARAM_POSITIONS) == set(Position)


def test_parameter_arms_are_distinct() -> None:
    # Two positions sharing a parameter arm would be one position.
    arms = list(PARAM_POSITIONS.values())
    assert len(set(arms)) == len(arms)


FRAME_POSITIONS = {Position.FRAME_FACTORY, Position.FRAME_CTOR, Position.FRAME_FIELD}


def test_result_positions_are_parameter_positions() -> None:
    # A concept requirement's result is the requirement's own constraint,
    # not a declared return; a frame's result is the slot its shape states
    # (`resumable_result_cpp`), whichever member hands it out; a lambda
    # has one result form.
    assert set(RESULT_POSITIONS) == (
        set(Position) - {Position.CONCEPT} - FRAME_POSITIONS - LAMBDA_PARAMETERS)


def test_deduced_and_moved_in_captures_are_disjoint() -> None:
    # `frame_reference` gives a capture one reference by the first group
    # that holds its kind.
    assert not set(DEDUCED_CAPTURES) & set(MOVED_IN_CAPTURES)
