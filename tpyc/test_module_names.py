"""The module a declaration is identified by (`public_module_name`), and the
parser's table of the private stubs that declare a public module's names."""
import ast
from pathlib import Path

import pytest

from tpyc import get_lib_dir
from tpyc.module_names import public_module_name
from tpyc.parse.imports import _PRIVATE_MODULE_PUBLIC_NAMES
from tpyc.parse.module_settings import read_module_settings


def _declared_module(name: str, path: Path) -> str:
    source = path.read_text()
    settings = read_module_settings(ast.parse(source), source)
    return public_module_name(name, settings.cpp_namespace)


@pytest.mark.parametrize("private, public", [
    row for row in _PRIVATE_MODULE_PUBLIC_NAMES.items()
    # Shares the namespace of `tpy`, though `tpy.extern` offers its names.
    if row[0] != "tpy._bootstrap._extern"])
def test_parser_table_row_is_the_declared_module(private: str, public: str) -> None:
    base = get_lib_dir() / "tpy" / Path(*private.split("."))
    if base.with_suffix(".py").is_file():
        assert _declared_module(private, base.with_suffix(".py")) == public
        return
    declared = _declared_module(private, base / "__init__.py")
    if declared == private:
        # A package that only re-exports states no namespace: its files do.
        assert {_declared_module(f"{private}.{path.stem}", path)
                for path in base.glob("_*.py") if path.stem != "__init__"} == {public}
    else:
        assert declared == public


@pytest.mark.parametrize("module, namespace, identity", [
    ("tpy._typing", "tpystd::typing", "typing"),
    ("tpy._builtins._list", "tpystd::builtins", "builtins"),
    ("tpy._version", None, "tpy._version"),
    ("pkg._a", None, "pkg._a"),
    ("pkg._sub.mod", None, "pkg._sub.mod"),
    ("_a", None, "_a"),
    # A namespace several modules may share is no identity.
    ("pkg._a", "tpystd::shared", "pkg._a"),
    ("os._native", "tpystd::os", "os._native"),
])
def test_module_identity(module: str, namespace: str | None, identity: str) -> None:
    assert public_module_name(module, namespace) == identity
