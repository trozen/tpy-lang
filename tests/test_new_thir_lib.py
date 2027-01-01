"""The minimal library of the new pipeline's test programs (`tests/new_thir/lib`).

It has the real library's files and declarations, fewer of each, so a program
that is right on it has to be right on the real one too. `_bootstrap` and `_typing`
are whole copies; any other declaration enters with a program that uses it. The operators
and constructors of the number types carry no C++ text here: they belong to the language, and the C++
output spells them.
"""
import ast
from pathlib import Path

import pytest

import settled_compare
from tpyc.compiler import CompiledModule, Compiler
from tpyc.parse.module_settings import module_kind
from tpyc.parse.nodes import TpyBinOp
from tpyc.testing import analysis_lines

_HERE = Path(__file__).resolve().parent / "new_thir"
_LIB = _HERE / "lib"
_REAL = _HERE.parents[1] / "lib" / "tpy"
_FILES = sorted(p.relative_to(_LIB).as_posix() for p in _LIB.rglob("*.py")
                if p.name != "testlib.py")
_NUMBERS = {"bool", "float", "float32", "int", "int8", "int32", "int64", "uint8", "uint64"}
_CASES = _HERE.parent / "cases" / "new_thir"
_PROGRAMS = sorted(p.parent.name for p in _CASES.glob("*/src"))


def _member(cls: str, member: ast.stmt) -> str:
    """The text of a member, or of a function with no class: `@cpp_template(...)` as the
    `@native(cpp_template=...)` it is short for, and an operator or a constructor of a number
    type without either."""
    if isinstance(member, ast.FunctionDef):
        for d in member.decorator_list:
            if isinstance(d, ast.Call) and ast.unparse(d.func) == "cpp_template":
                d.func = ast.Name("native")
                d.keywords.insert(0, ast.keyword("cpp_template", d.args.pop(0)))
        if cls in _NUMBERS and member.name.startswith("__"):
            member.decorator_list = [d for d in member.decorator_list
                                     if not ast.unparse(d).startswith("native(")]
    return ast.unparse(member)


def _declarations(path: Path) -> dict[str, list[str]]:
    """What a library file declares: the text of each function, method and
    protocol by name (one per overload), and the bases, the decorators and
    the exported names one by one."""
    out: dict[str, list[str]] = {}

    def add(name: str, *what: str) -> None:
        out.setdefault(name, []).extend(what)

    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.ClassDef):
            add(f"{node.name}: type parameters", *map(ast.unparse, node.type_params))
            add(f"{node.name}: base", *map(ast.unparse, node.bases))
            add(f"{node.name}: decorator", *map(ast.unparse, node.decorator_list))
            for member in node.body:
                if ast.unparse(member) != "...":
                    add(f"{node.name}.{getattr(member, 'name', 'body')}",
                        _member(node.name, member))
        elif isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "__all__":
            add("__all__", *map(ast.unparse, node.value.elts))
        elif isinstance(node, ast.ImportFrom):
            add("import", *(f"{'.' * node.level}{node.module}: {ast.unparse(a)}"
                            for a in node.names))
        else:
            add(getattr(node, "name", "statement"), _member("", node))
    return out


def _differences(mine: dict[str, list[str]], real: dict[str, list[str]]) -> list[str]:
    return [f"{name}: {text}" for name, texts in mine.items() for text in texts
            if text not in real.get(name, ())]


@pytest.mark.parametrize("file", _FILES)
def test_declares_what_the_real_library_does(file: str) -> None:
    # The real `print` is a macro, and this library has none.
    own = ["import: testlib: print"] if file == "builtins.py" else []
    assert _differences(_declarations(_LIB / file), _declarations(_REAL / file)) == own


@pytest.mark.parametrize("folder", ["_bootstrap", "_typing"])
def test_a_folder_of_the_language_is_a_whole_copy(folder: str) -> None:
    def files(root: Path) -> dict[str, str]:
        here = root / "tpy" / folder
        return {str(p.relative_to(here)): p.read_text() for p in here.rglob("*.py")}

    assert files(_LIB) == files(_REAL) != {}


def test_a_changed_declaration_is_found() -> None:
    real = _declarations(_REAL / "tpy/_core/_types.py")
    mine = _declarations(_LIB / "tpy/_core/_types.py")
    mine["int32.__add__"] = [mine["int32.__add__"][0].replace("-> int32", "-> bool")]
    mine["int32: base"] = ["Hashable"]
    assert [d.split(":")[0] for d in _differences(mine, real)] == ["int32", "int32.__add__"]


def copy_with_testlib(case: Path, to: Path) -> None:
    """The case's files for the real library, with the `print` of testlib: the same calls as
    on the test library, where the real one is a macro. A module of macros stays as it is: they take the `print` of the module that calls them."""
    own = "from tpy import *\n"
    src = case / "src"
    for source in src.rglob("*.py"):
        text = source.read_text()
        if module_kind(source) != "macro":
            assert text.count(own) == 1, source
            text = text.replace(own, "from testlib import print; " + own)
        target = to / source.relative_to(src)
        target.parent.mkdir(exist_ok=True)
        target.write_text(text)


def _module_name(file: Path, root: Path) -> str:
    parts = file.relative_to(root).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _analyzed(program: Path, libs: list[Path]) -> tuple[Compiler, list[CompiledModule]]:
    """The modules of the program itself, by name."""
    compiler = Compiler(program, default_int="int32", lib_dirs=libs)
    own = {_module_name(p, program.parent) for p in program.parent.rglob("*.py")} - {"main", "testlib"}
    return compiler, sorted((m for m in compiler.compile() if m.is_entry_point or m.name in own),
                            key=lambda m: m.name)


@pytest.mark.parametrize("program", _PROGRAMS)
def test_sema_decides_the_same_on_both_libraries(program: str, tmp_path: Path) -> None:
    (tmp_path / "testlib.py").write_text((_LIB / "testlib.py").read_text())
    copy_with_testlib(_CASES / program, tmp_path)
    compiler, small = _analyzed(_CASES / program / "src" / "main.py", [_LIB])
    other, real = _analyzed(tmp_path / "main.py", [tmp_path, _REAL])
    assert [m.name for m in small] == [m.name for m in real]
    assert len(small) == sum(
        module_kind(p) != "macro" for p in (_CASES / program / "src").rglob("*.py"))
    for a, b in zip(small, real):
        assert [d.message for d in a.analyzer.diagnostics] == [
            d.message for d in b.analyzer.diagnostics]
    assert settled_compare.check_modules([*small, *real]) == []

    def decided(c: Compiler, m: CompiledModule) -> list[str]:
        """Without the names in scope: the real library has more of them."""
        return [line for line in analysis_lines(c, m)
                if not line.startswith("init ") and " = SymbolKind." not in line]
    def compares(m: CompiledModule) -> list[object]:
        """The method that is picked for each comparison, if any: no line of `decided` tells."""
        records = m.analyzer.ctx.operations
        return [(found.how, found.call and found.call.method.name)
                for found in (records[e] for e in records if isinstance(e, TpyBinOp))]
    for a, b in zip(small, real):
        assert compares(a) == compares(b)
        lines = decided(compiler, a)
        assert lines and lines == decided(other, b)
