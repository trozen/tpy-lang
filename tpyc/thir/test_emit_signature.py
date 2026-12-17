"""The signature speller's position tables (`tpyc/thir/emit_signature.py`):
every position a parameter is declared at has exactly one arm, and every
position a result is declared at reads the same table. What an arm spells is
pinned by the snapshot cases, never here."""

from __future__ import annotations

from tpyc.thir.emit_signature import PARAM_POSITIONS, RESULT_POSITIONS, Position


def test_every_position_declares_parameters() -> None:
    assert set(PARAM_POSITIONS) == set(Position)


def test_parameter_arms_are_distinct() -> None:
    # Two positions sharing a parameter arm would be one position.
    arms = list(PARAM_POSITIONS.values())
    assert len(set(arms)) == len(arms)


def test_result_positions_are_parameter_positions() -> None:
    # A concept requirement's result is the requirement's own constraint,
    # not a declared return.
    assert set(RESULT_POSITIONS) == set(Position) - {Position.CONCEPT}

