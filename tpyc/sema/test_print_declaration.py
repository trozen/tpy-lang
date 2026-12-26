"""A call of `print` goes by what the library's `builtins` declares."""
import shutil
from pathlib import Path

import pytest

from tpyc import get_lib_dir
from tpyc.compiler import Compiler
from tpyc.diagnostics import SemanticError
from tpyc.parse.nodes import TpyCall
from tpyc.typesys import FunctionInfo

_REAL = '''@builtin_function("builtins.print")
def print(*args, sep: str = " ", end: str = "\\n"): ...
'''
_PLAIN = '''@dispatch
@native("show_int")
def print(x: int32) -> None: ...

@dispatch
@native("show_bool")
def print(x: bool) -> None: ...
'''


def _printed(source: str, lib: Path, tmp_path: Path) -> list[FunctionInfo]:
    """What each call of `print` in `source` calls."""
    (tmp_path / "prog.py").write_text(source)
    compiler = Compiler(tmp_path / "prog.py", default_int="int32", lib_dirs=[lib])
    entry = next(m for m in compiler.compile() if m.is_entry_point)
    return [n.resolved_function_info for n in entry.analyzer.ctx.expr_types
            if isinstance(n, TpyCall) and n.func_name == "print"]


@pytest.fixture
def plain(tmp_path: Path) -> Path:
    """The library, with a `print` that is two ordinary functions."""
    lib = tmp_path / "lib"
    shutil.copytree(get_lib_dir() / "tpy", lib, ignore=shutil.ignore_patterns("__pycache__"))
    funcs = lib / "tpy" / "_builtins" / "_funcs.py"
    text = funcs.read_text()
    assert text.count(_REAL) == 1
    funcs.write_text(text.replace(_REAL, _PLAIN))
    return lib


def test_an_ordinary_print_is_called_as_any_function(plain: Path, tmp_path: Path) -> None:
    calls = _printed("print(1)\nprint(True)\n", plain, tmp_path)
    assert [str(c.params[0].type) for c in calls] == ["int32", "bool"]
    with pytest.raises(SemanticError, match="print"):
        _printed("print(1, sep='-')\n", plain, tmp_path)


def test_the_print_of_the_library_takes_what_pythons_does(tmp_path: Path) -> None:
    [call] = _printed("print(1, 'a', sep='-')\n", get_lib_dir() / "tpy", tmp_path)
    assert call.special_handling and call.params == []


def test_print_works_without_any_library() -> None:
    [entry] = Compiler.from_source("print('a', sep='-')\n").compile()
    [call] = [n for n in entry.analyzer.ctx.expr_types if isinstance(n, TpyCall)]
    assert call.resolved_function_info.special_handling
