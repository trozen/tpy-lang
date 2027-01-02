"""How a binding may declare `__del__`."""
from __future__ import annotations

import pytest

from .. import get_lib_dir
from ..compiler import Compiler
from .nodes import ParseError


def _compile(decorator: str) -> None:
    Compiler.from_source(
        "from tpy.extern import native, cpp_template\n"
        "@native(\"std::string\")\n"
        "class NativeStr:\n"
        "    def __init__(self) -> None: ...\n"
        f"    {decorator}\n"
        "    def __del__(self) -> None: ...\n",
        lib_dirs=[get_lib_dir() / "tpy"]).compile()


@pytest.mark.parametrize("decorator", [
    "@native(\"clear\")",
    "@native(\"drop\", function=True)",
    "@cpp_template(\"drop({self})\")",
    "@native(cpp_template=\"drop({self})\")",
])
def test_no_other_function_for_a_destructor(decorator):
    with pytest.raises(ParseError, match="cannot be bound to another function"):
        _compile(decorator)


@pytest.mark.parametrize("decorator", ["", "@native"])
def test_a_destructor_may_be_declared(decorator):
    _compile(decorator)
