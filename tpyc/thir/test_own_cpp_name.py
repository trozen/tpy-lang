"""The validator's own-C++-name rule (`_check_own_cpp_name`): a binding
whose record gives it a C++ name of its own -- an `except E as x` capture --
is spelled by it at every node that names it, a handler's capture always
comes with that name, and a node spelled off the record it carries carries
its own name's record. A rebound parameter's body record is its owned copy
under its own name, so a read spelling the incoming name fails. No compiling
program reaches the failing arms, so they are pinned over hand-built THIR."""

from __future__ import annotations

from dataclasses import replace

import pytest

from ..typesys import INT32
from .nodes import (THIRAssign, THIRExceptHandler, THIRLiteral,
                    THIRName, THIRStrAppend, THIRTry)
from .source import BindingForm, BindingRepr, Held, Source
from .validate import THIRValidationError, validate_stmts


def _capture(name: str = "e") -> BindingRepr:
    return BindingRepr(name=name, site=None, type=INT32,
                       form=BindingForm.VALUE, cpp_name=f"__exc_{name}")


def _write(cpp_name: str | None) -> THIRAssign:
    return THIRAssign(
        target=THIRName(name="e", result_type=INT32, cpp_name=cpp_name),
        value=THIRLiteral(result_type=INT32, value=1), binding=_capture())


def _handler(binding: str | None, binding_cpp: str | None) -> THIRTry:
    return THIRTry(handlers=(THIRExceptHandler(
        cpp_type="::tpy::ValueError", binding=binding,
        binding_cpp=binding_cpp, body=()),))


def test_write_spelled_by_its_records_name_passes():
    validate_stmts("f", [_write("__exc_e")])


def test_write_missing_the_capture_name_raises():
    with pytest.raises(THIRValidationError, match="record's C\\+\\+ name"):
        validate_stmts("f", [_write(None)])


def test_handler_with_its_capture_name_passes():
    validate_stmts("f", [_handler("e", "__exc_e"), _handler(None, None)])


def test_handler_capture_without_a_cpp_name_raises():
    with pytest.raises(THIRValidationError, match="handler capture"):
        validate_stmts("f", [_handler("e", None)])


def test_cpp_name_without_a_capture_raises():
    with pytest.raises(THIRValidationError, match="handler capture"):
        validate_stmts("f", [_handler(None, "__exc_e")])


def _append(target: str) -> THIRStrAppend:
    return THIRStrAppend(target=target,
                         value=THIRLiteral(result_type=INT32, value=1),
                         binding=_capture())


def test_node_carrying_its_own_record_passes():
    validate_stmts("f", [_append("e")])


def test_node_carrying_another_names_record_raises():
    with pytest.raises(THIRValidationError, match="carries the record of"):
        validate_stmts("f", [_append("y")])


def _param() -> BindingRepr:
    return BindingRepr(name="s", site=None, type=INT32,
                       form=BindingForm.VALUE, is_param=True)


def _read_of(rec: BindingRepr, spelled: str | None) -> THIRAssign:
    read = replace(THIRName(name="s", result_type=INT32, cpp_name=spelled),
                   source=Source(held=Held.BORROWED, binding=rec))
    return THIRAssign(
        target=THIRName(name="e", result_type=INT32, cpp_name="__exc_e"),
        value=read, binding=_capture())


def test_body_read_spelling_the_incoming_name_raises():
    # The body's record is the owned copy under the parameter's own name.
    with pytest.raises(THIRValidationError, match="record's C\\+\\+ name"):
        validate_stmts("f", [_read_of(_param(), "__param_s")])
