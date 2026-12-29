"""A program's diagnostics and C++ do not depend on how `Compiler.prepare`
splits its modules into import-ordered analysis layers; a prepared compiler
refuses a program whose directory changes what the layers resolved."""

from itertools import groupby
from pathlib import Path

import pytest

from . import get_lib_dir
from .codegen_cpp import CodeGenOptions
from .compiler import CompiledModule, CompileError, Compiler, LayerReuseRefused
from .diagnostics import format_diagnostics
from .frontend_ir import (
    BoolLit, FromImport, FrontendModule, Function, Import, ImportName, NamedType,
    Return)
from .frontend_plugin import (
    FrontendOutput, FrontendPlugin, FrontendRegistry, WorkspaceContext)
from .module_run import ModuleRun
from .modules.resolver import ModuleResolver, resolution_drift

_LIB_DIRS = [get_lib_dir() / "tpy"]

# Two local modules, one of them generic, an `async def` and asyncio: every
# layer the asyncio split prepares has something to analyze.
_LOCAL_MODULES = {
    "shapes.py": (
        "from tpy import int32\n"
        "\n"
        "\n"
        "class Box[T]:\n"
        "    def __init__(self, v: T) -> None:\n"
        "        self.v = v\n"
        "\n"
        "\n"
        "def area(w: int32, h: int32) -> int32:\n"
        "    return w * h\n"),
    "tasks.py": (
        "import asyncio\n"
        "from tpy import int32\n"
        "from shapes import Box, area\n"
        "\n"
        "\n"
        "async def measure(b: Box[int32]) -> int32:\n"
        "    await asyncio.sleep(0)\n"
        "    return area(b.v, 2)\n"),
    "main.py": (
        "import asyncio\n"
        "from shapes import Box\n"
        "from tasks import measure\n"
        "\n"
        "\n"
        "def main() -> None:\n"
        "    print(asyncio.run(measure(Box(3))))\n"
        "\n"
        "\n"
        "main()\n"),
}

# asyncio and two implicit-stdlib modules no prepared layer holds: under the
# asyncio split `tpy.sync` / `tpy.atomic` are ordered after asyncio's
# closure, under a single program layer among it.
_LATE_IMPLICIT = {
    "main.py": (
        "import asyncio\n"
        "from tpy import uint32\n"
        "from tpy.atomic import Atomic\n"
        "from tpy.sync import Mutex\n"
        "\n"
        "\n"
        "async def bump(n: uint32) -> uint32:\n"
        "    await asyncio.sleep(0)\n"
        "    return n + 1\n"
        "\n"
        "\n"
        "def main() -> None:\n"
        "    counter = Atomic[uint32](1)\n"
        "    counter.fetch_add(asyncio.run(bump(2)))\n"
        "    m = Mutex.new(counter.load())\n"
        "    with m.lock() as g:\n"
        "        print(g.get())\n"
        "\n"
        "\n"
        "main()\n"),
}

# A resolver macro the dependency's BODY calls writes macro-module state that
# an importer's function macro reads: the dependency's bodies are analyzed
# before the importer's macros run, in one layer or two.
_OBSERVER = {
    "state_mac.py": (
        "__tpy__ = {'mod': 'macro'}\n"
        "from tpyc.macro_api import ast, function_macro, resolver_macro\n"
        "values = []\n"
        "\n"
        "\n"
        "@resolver_macro\n"
        "def publish(ctx, x):\n"
        "    # A resolver may run again: the write is idempotent.\n"
        "    values[:] = [17]\n"
        "    return ctx.function('ident')\n"
        "\n"
        "\n"
        "@function_macro\n"
        "def observe(ctx):\n"
        "    ctx.body[:] = [ast.return_(ast.int_lit(len(values)))]\n"),
    "support.py": (
        "from tpy import int32\n"
        "from state_mac import publish\n"
        "\n"
        "\n"
        "def ident(x: int32) -> int32:\n"
        "    return x\n"
        "\n"
        "\n"
        "def value() -> int32:\n"
        "    return publish(17)\n"),
    "main.py": (
        "from tpy import int32\n"
        "from support import value\n"
        "from state_mac import observe\n"
        "\n"
        "\n"
        "@observe\n"
        "def observed() -> int32:\n"
        "    return 42\n"
        "\n"
        "\n"
        "print(value(), observed())\n"),
}

# The same state read by a class macro.
_CLASS_OBSERVER = {
    "state_mac.py": _OBSERVER["state_mac.py"] + (
        "\n"
        "\n"
        "from tpyc.macro_api import class_macro\n"
        "\n"
        "\n"
        "@class_macro\n"
        "def observe_cls(cls):\n"
        "    cls.add_method_from_source(\n"
        "        f'def seen(self) -> int:\\n    return {len(values)}')\n"),
    "support.py": _OBSERVER["support.py"],
    "main.py": (
        "from support import value\n"
        "from state_mac import observe_cls\n"
        "\n"
        "\n"
        "@observe_cls\n"
        "class C:\n"
        "    def __init__(self) -> None:\n"
        "        pass\n"
        "\n"
        "\n"
        "print(value(), C().seen())\n"),
}

# An import cycle re-exporting what a module-level builder of an earlier
# component emitted.
_CYCLE_REEXPORT = {
    "m_builder.py": (
        "__tpy__ = {'mod': 'macro'}\n"
        "from tpyc.macro_api import (builder_macro, builder_terminal, types,\n"
        "                            ast, MacroArgs)\n"
        "\n"
        "\n"
        "@builder_macro\n"
        "class Maker:\n"
        "    def __init__(self, ctx, args):\n"
        "        pass\n"
        "\n"
        "    @builder_terminal\n"
        "    def make(self, ctx, args):\n"
        "        ctx.emit_record('BuiltRec', [('v', types.int32)], methods=[])\n"
        "        name = ctx.emit_function('built_fn', [], types.int32,\n"
        "                                 [ast.return_(ast.int_lit(7))])\n"
        "        ctx.replace_call(name, MacroArgs())\n"),
    "a.py": (
        "from tpy import int32\n"
        "from m_builder import Maker\n"
        "\n"
        "m = Maker()\n"
        "x: int32 = m.make()\n"),
    "z.py": (
        "from tpy import int32\n"
        "from a import BuiltRec, built_fn\n"
        "import c\n"
        "\n"
        "\n"
        "def f() -> int32:\n"
        "    return c.g()\n"),
    "c.py": (
        "from tpy import int32\n"
        "from z import BuiltRec, built_fn\n"
        "import z\n"
        "\n"
        "\n"
        "def g() -> int32:\n"
        "    b = BuiltRec(1)\n"
        "    return built_fn() + b.v\n"),
    "main.py": "import c\nprint(c.g())\n",
}

# An implicit-stdlib-front module importing an inferred global of a module
# outside the front.
_FRONT_INFERRED_GLOBAL = {
    "zproduce.py": "answer = 7\n",
    "tpy/extra_probe.py": (
        "from zproduce import answer\n"
        "from tpy import int32\n"
        "\n"
        "\n"
        "def run() -> int32:\n"
        "    return answer\n"),
    "main.py": "from tpy.extra_probe import run\nprint(run())\n",
}

# A package initializer importing a module that imports the package's own
# submodule: the package is already loading, so this is not an import cycle.
_PACKAGE_INIT_IMPORTS_HELPER = {
    "pkg/__init__.py": (
        "import helper\n"
        "print(\"package\")\n"
        "\n"
        "\n"
        "def f() -> int:\n"
        "    return helper.read()\n"),
    "pkg/sub.py": (
        "def value() -> int:\n"
        "    return 17\n"),
    "helper.py": (
        "import pkg.sub\n"
        "\n"
        "\n"
        "def read() -> int:\n"
        "    return pkg.sub.value()\n"),
    "main.py": "import pkg\nprint(pkg.f())\n",
}


# A class macro in a package initializer writes macro-module state that an
# eager function macro of a module loading only the package's submodule
# reads: `import zzpack.sub` runs `zzpack/__init__.py` first, so `observed`
# returns 1.
_STATE_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import ast, class_macro, function_macro\n"
    "values = []\n"
    "\n"
    "\n"
    "@class_macro\n"
    "def publish(cls):\n"
    "    values.append(17)\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def publish_fn(ctx):\n"
    "    values.append(17)\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def observe(ctx):\n"
    "    ctx.body[:] = [ast.return_(ast.int_lit(len(values)))]\n")
_OBSERVED = (
    "from state_mac import observe\n"
    "\n"
    "\n"
    "@observe\n"
    "def observed() -> int32:\n"
    "    return 42\n")
_PACKAGE_STATE = {
    "state_mac.py": _STATE_MAC,
    "zzpack/__init__.py": (
        "from state_mac import publish\n"
        "\n"
        "\n"
        "@publish\n"
        "class Marker:\n"
        "    pass\n"),
    "zzpack/sub.py": "from tpy import int32\n\n\ndef value() -> int32:\n    return 5\n",
    "main.py": ("from tpy import int32\nimport zzpack.sub\n" + _OBSERVED
                + "\n\nprint(zzpack.sub.value(), observed())\n"),
}
# The submodule reached by `from zzpack.sub import value`.
_PACKAGE_STATE_FROM = {
    **_PACKAGE_STATE,
    "main.py": ("from tpy import int32\nfrom zzpack.sub import value\n" + _OBSERVED
                + "\n\nprint(value(), observed())\n"),
}
# The state written by a function macro of the package initializer.
_PACKAGE_STATE_FUNCTION_MACRO = {
    **_PACKAGE_STATE,
    "zzpack/__init__.py": (
        "from state_mac import publish_fn\n"
        "\n"
        "\n"
        "@publish_fn\n"
        "def marker() -> None:\n"
        "    pass\n"),
}
# The submodule itself reads the state its package initializer wrote.
_PACKAGE_STATE_SUBMODULE = {
    **_PACKAGE_STATE,
    "zzpack/sub.py": "from tpy import int32\n" + _OBSERVED,
    "main.py": "import zzpack.sub\n\nprint(zzpack.sub.observed())\n",
}
# The package initializer imports the submodule too: the package's edge to
# its submodule stays, and the importer still follows the package.
_PACKAGE_STATE_INIT_IMPORTS_SUB = {
    **_PACKAGE_STATE,
    "zzpack/__init__.py": "import zzpack.sub\n" + _PACKAGE_STATE["zzpack/__init__.py"],
}
# A module imported before the package loads the package's submodule: the
# package still comes before the module reading its state.
_PACKAGE_STATE_HELPER_FIRST = {
    **_PACKAGE_STATE,
    "helper.py": "import zzpack.sub\n\n\ndef read() -> int:\n    return zzpack.sub.value()\n",
    "main.py": ("from tpy import int32\nimport helper\nimport zzpack\n" + _OBSERVED
                + "\n\nprint(helper.read(), observed())\n"),
}
# Two packages each importing the other's submodule, neither an import cycle:
# their C++ does not depend on which one a layer split analyzes first.
_MUTUAL_PACKAGES = {
    "pkgA/__init__.py": "import pkgB.sub\nprint(\"A\")\n\n\ndef fa() -> int:\n    return pkgB.sub.vb()\n",
    "pkgA/sub.py": "def va() -> int:\n    return 1\n",
    "pkgB/__init__.py": "import pkgA.sub\nprint(\"B\")\n\n\ndef fb() -> int:\n    return pkgA.sub.va()\n",
    "pkgB/sub.py": "def vb() -> int:\n    return 2\n",
}


def _write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root / "main.py"


def _outputs(compiler: Compiler, modules: list[CompiledModule]
             ) -> tuple[set[str], list[str], dict[str, tuple[str, str]]]:
    options = CodeGenOptions(emit_source_comments=True, comment_line_numbers=False)
    diags = [line for _, line in format_diagnostics(compiler, modules)]
    code = {m.name: compiler.generate_code_to_strings(m, options) for m in modules}
    return {m.name for m in modules}, diags, code


@pytest.mark.parametrize("files,layer", [
    (_LOCAL_MODULES, "asyncio"), (_LATE_IMPLICIT, "asyncio"),
    (_OBSERVER, "support"), (_CLASS_OBSERVER, "support"),
    (_CYCLE_REEXPORT, "a"), (_FRONT_INFERRED_GLOBAL, "zproduce"),
    (_PACKAGE_INIT_IMPORTS_HELPER, "helper"),
    (_PACKAGE_STATE, "zzpack.sub"), (_PACKAGE_STATE_FROM, "zzpack.sub"),
    (_PACKAGE_STATE_FUNCTION_MACRO, "zzpack.sub"), (_PACKAGE_STATE_SUBMODULE, "zzpack.sub"),
    (_PACKAGE_STATE_INIT_IMPORTS_SUB, "zzpack.sub"), (_PACKAGE_STATE_HELPER_FIRST, "helper"),
    ({**_MUTUAL_PACKAGES, "main.py": "import pkgA\nprint(pkgA.fa())\n"}, "pkgB"),
    ({**_MUTUAL_PACKAGES, "main.py": "import pkgB\nprint(pkgB.fb())\n"}, "pkgA"),
], ids=["local_modules", "late_implicit", "macro_state_observer",
        "macro_state_class_observer", "cycle_reexports_builder_names",
        "front_imports_inferred_global", "package_init_imports_helper",
        "package_state", "package_state_from_import", "package_state_function_macro",
        "package_state_submodule_reads", "package_state_init_imports_sub",
        "package_state_helper_first", "mutual_packages_a", "mutual_packages_b"])
def test_layer_split_does_not_change_output(files, layer, tmp_path):
    entry = _write(tmp_path, files)
    single = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    expected = _outputs(single, single.compile())

    layered = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    layered.prepare([[layer]])
    assert layer in layered.compile_order and "main" not in layered.compile_order
    actual = _outputs(layered, layered.finish())

    # The compile ORDER may differ (each layer puts its own implicit-stdlib
    # modules first); the modules, diagnostics and C++ may not.
    assert actual[0] == expected[0]
    assert actual[1] == expected[1]
    for name in expected[2]:
        assert actual[2][name] == expected[2][name], name


def _observed(compiler: Compiler, module: str) -> int:
    fn = next(f for f in compiler.modules[module].ast.functions if f.name == "observed")
    return fn.body[0].value.expr.value


@pytest.mark.parametrize("layered", [False, True], ids=["one_layer", "two_layers"])
def test_dependency_bodies_run_before_importer_macros(layered, tmp_path):
    # The state is written while the dependency's body is analyzed (a
    # resolver call in it), so the importer's eager macro sees it only if
    # that body analysis comes first.
    entry = _write(tmp_path, _OBSERVER)
    compiler = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    if layered:
        compiler.prepare([["support"]])
        compiler.finish()
    else:
        compiler.compile()
    assert _observed(compiler, "main") == 1


@pytest.mark.parametrize("files,reader", [
    (_PACKAGE_STATE, "main"), (_PACKAGE_STATE_FROM, "main"),
    (_PACKAGE_STATE_FUNCTION_MACRO, "main"), (_PACKAGE_STATE_SUBMODULE, "zzpack.sub"),
    (_PACKAGE_STATE_INIT_IMPORTS_SUB, "main"), (_PACKAGE_STATE_HELPER_FIRST, "main"),
], ids=["import", "from_import", "function_macro", "submodule_reads",
        "init_imports_sub", "helper_first"])
def test_package_initializer_runs_before_its_submodule_loads(files, reader, tmp_path):
    entry = _write(tmp_path, files)
    single = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    single.compile()
    assert not any(single._is_import_cycle(c) for c in single.compile_components)
    assert _observed(single, reader) == 1

    layered = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    layered.prepare([["helper" if "helper.py" in files else "zzpack.sub"]])
    layered.finish()
    assert _observed(layered, reader) == 1


# Class macros append their digit to one list that `observe` reads as a
# number, so `observed` returns the order the writers ran in.
_ORDER_MAC = (
    "__tpy__ = {'mod': 'macro'}\n"
    "from tpyc.macro_api import ast, class_macro, function_macro\n"
    "values = []\n"
    "\n"
    "\n"
    "def _writer(digit):\n"
    "    def write(cls):\n"
    "        values.append(digit)\n"
    "        return cls\n"
    "    return class_macro(write)\n"
    "\n"
    "\n"
    "publish, first, second, third = (_writer(d) for d in (1, 1, 2, 3))\n"
    "\n"
    "\n"
    "@function_macro\n"
    "def observe(ctx):\n"
    "    n = 0\n"
    "    for value in values:\n"
    "        n = n * 10 + value\n"
    "    ctx.body[:] = [ast.return_(ast.int_lit(n))]\n")


_MACRO_DEPS = "__tpy__ = {'mod': 'macro'}\nfrom tpyc.macro_api import macro_deps\n"


def _writer(macro: str, name: str = "Marker") -> str:
    return f"from state_mac import {macro}\n\n\n@{macro}\nclass {name}:\n    pass\n"


_READER = "from tpy import int32\n" + _OBSERVED


def _overdrop(importer: str, writer: str) -> dict[str, str]:
    # `importer` loads `helper`, which loads `importer.sub` while `importer`
    # is still loading, then `writer.sub`: `writer` runs before `importer`'s
    # eager macro whichever name sorts first.
    return {
        "state_mac.py": _ORDER_MAC,
        f"{importer}/__init__.py": f"import helper\nimport {writer}.sub\n" + _READER,
        f"{importer}/sub.py": "def x() -> int:\n    return 1\n",
        f"{writer}/__init__.py": "import helper\n" + _writer("publish"),
        f"{writer}/sub.py": "def y() -> int:\n    return 2\n",
        "helper.py": f"import {importer}.sub\n",
        "main.py": f"import {importer}\n\nprint({importer}.observed())\n",
    }


# Each program's eager macro sees the macro-module state CPython's import
# order has written by then: (files, reader, CPython's value, a layer that
# loads as CPython does).
_LOAD_ORDER_CASES = {
    # `import a.b.c` from `a/__init__.py`: `a.b` runs before `a.b.c`.
    "nested_package": ({
        "state_mac.py": _ORDER_MAC,
        "a/__init__.py": "import a.b.c\n",
        "a/b/__init__.py": _writer("publish"),
        "a/b/c.py": _READER,
        "main.py": "import a.b.c\n\nprint(a.b.c.observed())\n",
    }, "a.b.c", 1, "a.b"),
    "package_reached_back_aaa_zzz": (_overdrop("aaa", "zzz"), "aaa", 1, "helper"),
    "package_reached_back_zzz_aaa": (_overdrop("zzz", "aaa"), "zzz", 1, "helper"),
    # A macro-only submodule still runs its package initializer first.
    "macro_only_submodule": ({
        "zzpack/__init__.py": "from zzpack.mac import publish\n\n\n@publish\nclass Marker:\n    pass\n",
        "zzpack/mac.py": _ORDER_MAC,
        "main.py": ("from tpy import int32\nfrom zzpack.mac import observe\n\n\n"
                    "@observe\ndef observed() -> int32:\n    return 42\n\n\nprint(observed())\n"),
    }, "main", 1, "zzpack"),
    # Sibling imports run in statement order, not by name.
    "sibling_imports": ({
        "state_mac.py": _ORDER_MAC,
        "zzz.py": _writer("first", "Z"),
        "aaa.py": _writer("second", "A"),
        "main.py": "import zzz\nimport aaa\n" + _READER + "\n\nprint(observed())\n",
    }, "main", 12, "zzz"),
    "relative_then_plain": ({
        "state_mac.py": _ORDER_MAC,
        "pkg/__init__.py": "from .zfirst import Z\nimport asecond\n" + _READER,
        "pkg/zfirst.py": _writer("first", "Z"),
        "asecond.py": _writer("second", "A"),
        "main.py": "import pkg\n\nprint(pkg.observed())\n",
    }, "pkg", 12, "pkg.zfirst"),
    "from_list_submodules": ({
        "state_mac.py": _ORDER_MAC,
        "pkg/__init__.py": "",
        "pkg/zsub.py": _writer("first", "Z"),
        "pkg/asub.py": _writer("second", "A"),
        "plainmod.py": _writer("third", "P"),
        "main.py": ("from pkg import zsub, asub\nimport plainmod\n" + _READER
                    + "\n\nprint(observed())\n"),
    }, "main", 123, "pkg.zsub"),
    # Two packages each importing the other's submodule: the one the
    # program loads first runs the other inside it, as CPython does.
    "mutual_packages": ({
        "state_mac.py": _ORDER_MAC,
        "aaa/__init__.py": "import zzz.sub\n" + _READER,
        "aaa/sub.py": "def x() -> int:\n    return 1\n",
        "zzz/__init__.py": "import aaa.sub\n" + _writer("publish"),
        "zzz/sub.py": "def y() -> int:\n    return 2\n",
        "main.py": "import aaa\n\nprint(aaa.observed())\n",
    }, "aaa", 1, "aaa"),
    # An implicit-stdlib module loading a package's submodule pulls the
    # package initializer into the front ahead of it.
    "front_loads_package": ({
        "state_mac.py": _ORDER_MAC,
        "tpy/__init__.py": "",
        "tpy/extra_probe.py": "from tpy import int32\nimport zzpack.sub\n" + _OBSERVED,
        "zzpack/__init__.py": _writer("publish"),
        "zzpack/sub.py": "def x() -> int:\n    return 17\n",
        "main.py": "from tpy.extra_probe import observed\n\nprint(observed())\n",
    }, "tpy.extra_probe", 1, "zzpack"),
    # A front module's macro import loads its `macro_deps` chain, which
    # joins the front ahead of it.
    "front_nested_macro_deps": ({
        "state_mac.py": _ORDER_MAC,
        "tpy/__init__.py": "",
        "tpy/extra_probe.py": "import outer\n" + _READER,
        "outer.py": _MACRO_DEPS + "macro_deps('inner')\n",
        "inner.py": _MACRO_DEPS + "macro_deps('writer')\n",
        "writer.py": _writer("first"),
        "main.py": "from tpy.extra_probe import observed\n\nprint(observed())\n",
    }, "tpy.extra_probe", 1, "writer"),
    # Two statements from one package load their submodules at their own
    # positions: `pkg.zsub`, then `mid`, then `pkg.asub`.
    "from_list_split_statements": ({
        "state_mac.py": _ORDER_MAC,
        "pkg/__init__.py": "",
        "pkg/zsub.py": _writer("first", "Z"),
        "mid.py": _writer("second", "M"),
        "pkg/asub.py": _writer("third", "A"),
        "main.py": ("from pkg import zsub\nimport mid\nfrom pkg import asub\n" + _READER
                    + "\n\nprint(observed())\n"),
    }, "main", 123, "pkg.zsub"),
    # `from pkg import b, a` loads `pkg.b` first.
    "from_list_order": ({
        "state_mac.py": _ORDER_MAC,
        "pkg/__init__.py": "",
        "pkg/b.py": _writer("first", "B"),
        "pkg/a.py": _writer("second", "A"),
        "main.py": "from pkg import b, a\n" + _READER + "\n\nprint(observed())\n",
    }, "main", 12, "pkg.b"),
    # `pkg/__init__.py` promotes `otherpkg.attr`, which holds up nothing
    # `pkg.reader` needs: the package compiles before its reader.
    "package_before_reader": ({
        "state_mac.py": _ORDER_MAC,
        "otherpkg/__init__.py": "",
        "otherpkg/attr.py": "def answer() -> int:\n    return 3\n",
        "pkg/__init__.py": "from otherpkg import attr\n" + _writer("first"),
        "pkg/reader.py": _READER,
        "main.py": "import pkg.reader\nimport otherpkg.attr\n\nprint(pkg.reader.observed())\n",
    }, "pkg.reader", 1, "pkg"),
    # A star import loads the submodules `__all__` lists.
    "star_all_children": ({
        "state_mac.py": _ORDER_MAC,
        "pkg/__init__.py": "__all__ = ['sub']\n",
        "pkg/sub.py": _writer("first"),
        "mid.py": _writer("second"),
        "main.py": "from pkg import *\nimport mid\nimport pkg.sub\n" + _READER
                   + "\n\nprint(observed())\n",
    }, "main", 12, "pkg.sub"),
    # A front module importing a macro module an earlier module imported
    # still has its nested `macro_deps` as imports.
    "front_repeated_nested_macro_deps": ({
        "state_mac.py": _ORDER_MAC,
        "tpy/__init__.py": "",
        "early.py": "import outer\n",
        "tpy/extra_probe.py": "import outer\n" + _READER,
        "outer.py": _MACRO_DEPS + "macro_deps('inner')\n",
        "inner.py": _MACRO_DEPS + "macro_deps('writer')\n",
        "writer.py": _writer("first"),
        "main.py": "import early\nimport tpy.extra_probe\n\nprint(tpy.extra_probe.observed())\n",
    }, "tpy.extra_probe", 1, "early"),
    # A package initializer finished before a front module's package joins
    # the front only where the order already puts it first: `pkg.mid`
    # follows the front, so `zzz`'s function macro runs before its reader.
    "front_package_after_the_front": ({
        "state_mac.py": _STATE_MAC,
        "tpy/__init__.py": "",
        "tpy/extra_probe.py": "import pkg.mid.leaf\n",
        "helper.py": "import pkg.mid.leaf\n",
        "zzz.py": ("from state_mac import publish_fn\n\n\n"
                   "@publish_fn\ndef go() -> int:\n    return 1\n"),
        "pkg/__init__.py": "import helper\n",
        "pkg/mid/__init__.py": "import pkg\nimport zzz\nfrom tpy import int32\n" + _OBSERVED,
        "pkg/mid/leaf.py": "import tpy.extra_probe\n",
        "main.py": "import pkg\nimport pkg.mid\nprint(pkg.mid.observed())\n",
    }, "pkg.mid", 1, "zzz"),
    # An explicit import of the coroutine runtime keeps its statement
    # position when no `async def` needs it.
    "coroutine_runtime_explicit": ({
        "state_mac.py": _ORDER_MAC,
        "tpy/__init__.py": "",
        "tpy/extra_probe.py": _writer("first"),
        "tpy/coro.py": _writer("second"),
        "main.py": "import tpy.extra_probe\nimport tpy.coro\n" + _READER
                   + "\n\nprint(observed())\n",
    }, "main", 12, "tpy.extra_probe"),
    # The coroutine runtime is discovered at its first `async` owner,
    # before that owner finishes.
    "coroutine_runtime_first_owner": ({
        "state_mac.py": _ORDER_MAC,
        "firstmod.py": _writer("first") + "\n\nasync def ready() -> int:\n    return 3\n",
        "secondmod.py": _writer("second"),
        "main.py": "import firstmod\nimport secondmod\n" + _READER
                   + "\n\nprint(observed())\n",
    }, "main", 12, "firstmod"),
    # A macro import loads its `macro_deps` at its statement.
    "macro_deps_at_import": ({
        "state_mac.py": _ORDER_MAC,
        "dep_mac.py": _MACRO_DEPS + "macro_deps('zzz', 'aaa')\n",
        "zzz.py": _writer("first", "Z"),
        "aaa.py": _writer("second", "A"),
        "mmm.py": _writer("third", "M"),
        "main.py": "import dep_mac\nimport mmm\n" + _READER + "\n\nprint(observed())\n",
    }, "main", 123, "zzz"),
    # A macro-only package initializer loads its `macro_deps` before its
    # submodule.
    "macro_only_package_init": ({
        "state_mac.py": _ORDER_MAC,
        "pkg/__init__.py": _MACRO_DEPS + "macro_deps('writer')\n",
        "pkg/mod.py": _writer("second"),
        "writer.py": _writer("first"),
        "main.py": "import pkg.mod\n" + _READER + "\n\nprint(observed())\n",
    }, "main", 12, "pkg.mod"),
    # A macro-only module named in a from-list loads its `macro_deps` there.
    "macro_only_from_list": ({
        "state_mac.py": _ORDER_MAC,
        "zzpack/__init__.py": "",
        "zzpack/mac.py": _MACRO_DEPS + "macro_deps('writer')\n",
        "writer.py": _writer("first"),
        "middle.py": _writer("second"),
        "main.py": "from zzpack import mac\nimport middle\n" + _READER
                   + "\n\nprint(observed())\n",
    }, "main", 12, "writer"),
    "relative_from_list": ({
        "state_mac.py": _ORDER_MAC,
        "pkg/__init__.py": "from . import zsub, asub\nimport plainmod\n" + _READER,
        "pkg/zsub.py": _writer("first", "Z"),
        "pkg/asub.py": _writer("second", "A"),
        "plainmod.py": _writer("third", "P"),
        "main.py": "import pkg\n\nprint(pkg.observed())\n",
    }, "pkg", 123, "pkg.zsub"),
    "one_statement_imports": ({
        "state_mac.py": _ORDER_MAC,
        "zzz.py": _writer("first", "Z"),
        "aaa.py": _writer("second", "A"),
        "main.py": "import zzz, aaa\n" + _READER + "\n\nprint(observed())\n",
    }, "main", 12, "zzz"),
    # An import cycle finishes where CPython finishes its first member.
    "cycle_against_sibling": ({
        "state_mac.py": _ORDER_MAC,
        "cyc_z.py": "import cyc_y\n",
        "cyc_y.py": "import cyc_z\n" + _writer("first", "Y"),
        "aaa.py": _writer("second", "A"),
        "main.py": "import cyc_z\nimport aaa\n" + _READER + "\n\nprint(observed())\n",
    }, "main", 12, "cyc_z"),
    # `mutual_packages` with the names swapped: the program's order decides,
    # not the names.
    "mutual_packages_mirror": ({
        "state_mac.py": _ORDER_MAC,
        "zzz/__init__.py": "import aaa.sub\n" + _READER,
        "zzz/sub.py": "def x() -> int:\n    return 1\n",
        "aaa/__init__.py": "import zzz.sub\n" + _writer("publish"),
        "aaa/sub.py": "def y() -> int:\n    return 2\n",
        "main.py": "import zzz\n\nprint(zzz.observed())\n",
    }, "zzz", 1, "zzz"),
    # The coroutine runtime an `async def` imports without a statement is
    # loaded ahead of the program, so the async module keeps its place.
    "coroutine_runtime_first": ({
        "state_mac.py": _ORDER_MAC,
        "zzz.py": _writer("first", "Z"),
        "amod.py": _writer("second", "B") + "\n\nasync def tick() -> int:\n    return 1\n",
        "aaa.py": _writer("third", "A"),
        "main.py": "import zzz\nimport amod\nimport aaa\n" + _READER
                   + "\n\nprint(observed())\n",
    }, "main", 123, "zzz"),
    # A front module's macro-only import loads the compiled package
    # initializer above it, which joins the front ahead of it.
    "front_macro_only_child_of_package": ({
        "state_mac.py": _ORDER_MAC,
        "tpy/__init__.py": "",
        "tpy/extra_probe.py": "import zzpack.mac\n" + _READER,
        "zzpack/__init__.py": _writer("first"),
        "zzpack/mac.py": "__tpy__ = {'mod': 'macro'}\n",
        "main.py": "import tpy.extra_probe\nprint(tpy.extra_probe.observed())\n",
    }, "tpy.extra_probe", 1, "zzpack"),
    # A front module's macro import names a module an earlier importer
    # loaded, whose macro-only package initializer's `macro_deps` join the
    # front too.
    "front_macro_deps_through_known_package_init": ({
        "state_mac.py": _ORDER_MAC,
        "tpy/__init__.py": "",
        "tpy/extra_probe.py": "import outer\n" + _READER,
        "outer.py": _MACRO_DEPS + "macro_deps('ns.leaf')\n",
        "ns/__init__.py": _MACRO_DEPS + "macro_deps('writer')\n",
        "ns/leaf.py": "",
        "writer.py": _writer("first"),
        "early.py": "import ns.leaf\n",
        "main.py": "import early\nimport tpy.extra_probe\nprint(tpy.extra_probe.observed())\n",
    }, "tpy.extra_probe", 1, "early"),
    # The same through a macro import both importers share.
    "front_repeated_macro_deps_into_macro_package": ({
        "state_mac.py": _ORDER_MAC,
        "tpy/__init__.py": "",
        "early.py": "import outer\n",
        "tpy/extra_probe.py": "import outer\n" + _READER,
        "outer.py": _MACRO_DEPS + "macro_deps('macpkg.sub')\n",
        "macpkg/__init__.py": _MACRO_DEPS + "macro_deps('writer')\n",
        "macpkg/sub.py": "def ok() -> int:\n    return 1\n",
        "writer.py": _writer("first"),
        "main.py": "import early\nimport tpy.extra_probe\n\nprint(tpy.extra_probe.observed())\n",
    }, "tpy.extra_probe", 1, "early"),
    # Two macro-only modules naming each other in `macro_deps`: a front
    # module importing either loads `writer`, which `outer` names.
    "front_macro_deps_cycle": ({
        "state_mac.py": _ORDER_MAC,
        "tpy/__init__.py": "",
        "outer.py": _MACRO_DEPS + "macro_deps('inner', 'writer')\n",
        "inner.py": _MACRO_DEPS + "macro_deps('outer')\n",
        "writer.py": _writer("first"),
        "early.py": "import outer\n",
        "tpy/extra_probe.py": "import inner\n" + _READER,
        "main.py": "import early\nimport tpy.extra_probe\nprint(tpy.extra_probe.observed())\n",
    }, "tpy.extra_probe", 1, "early"),
    # A macro-only package naming a macro module that names the package's
    # own submodule: loading that submodule meets the package entered but
    # not done, and `outer` still loads `writer` through it.
    "front_macro_package_reached_from_its_dep": ({
        "state_mac.py": _ORDER_MAC,
        "tpy/__init__.py": "",
        "pkg/__init__.py": _MACRO_DEPS + "macro_deps('outer', 'writer')\n",
        "pkg/sub.py": "X = 1\n",
        "outer.py": _MACRO_DEPS + "macro_deps('pkg.sub')\n",
        "writer.py": _writer("first"),
        "early.py": "import pkg\n",
        "tpy/extra_probe.py": "import outer\n" + _READER,
        "main.py": "import early\nimport tpy.extra_probe\nprint(tpy.extra_probe.observed())\n",
    }, "tpy.extra_probe", 1, "early"),
    # The same without a front module: `reader` imports `writer` however the
    # program is split.
    "macro_package_reached_from_its_dep": ({
        "state_mac.py": _ORDER_MAC,
        "pkg/__init__.py": _MACRO_DEPS + "macro_deps('outer', 'writer')\n",
        "pkg/sub.py": "X = 1\n",
        "outer.py": _MACRO_DEPS + "macro_deps('pkg.sub')\n",
        "writer.py": _writer("first"),
        "early.py": "import pkg\n",
        "reader.py": "import outer\n" + _READER,
        "main.py": "import early\nimport reader\nprint(reader.observed())\n",
    }, "reader", 1, "early"),
    # A plain module named like the namespace package of a front module's
    # macro-only import is no package initializer of it: it stays after
    # `early`.
    "front_plain_module_named_like_a_package": ({
        "state_mac.py": _ORDER_MAC,
        "tpy/__init__.py": "",
        "nonpkg.py": _writer("first"),
        "nonpkg/mac.py": "__tpy__ = {'mod': 'macro'}\n",
        "early.py": _writer("second"),
        "tpy/extra_probe.py": "import nonpkg.mac\n",
        "main.py": "import early\nimport nonpkg\nimport tpy.extra_probe\n" + _READER
                   + "\n\nprint(observed())\n",
    }, "main", 21, "early"),
    # A front module's own macro-only package loads its `macro_deps` before
    # the module, which they join in the front.
    "front_module_of_a_macro_package": ({
        "state_mac.py": _ORDER_MAC,
        "tpy/__init__.py": "",
        "tpy/macpkg/__init__.py": _MACRO_DEPS + "macro_deps('writer')\n",
        "tpy/macpkg/extra.py": _READER,
        "writer.py": _writer("first"),
        "early.py": "X = 1\n",
        "main.py": "import early\nimport tpy.macpkg.extra\nprint(tpy.macpkg.extra.observed())\n",
    }, "tpy.macpkg.extra", 1, "early"),
}


@pytest.mark.parametrize("case", list(_LOAD_ORDER_CASES))
def test_macro_state_follows_cpython_load_order(case, tmp_path):
    files, reader, value, layer = _LOAD_ORDER_CASES[case]
    entry = _write(tmp_path, files)
    single = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    expected = _outputs(single, single.compile())
    assert _observed(single, reader) == value

    layered = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    layered.prepare([[layer]])
    assert layer in layered.compile_order and "main" not in layered.compile_order
    actual = _outputs(layered, layered.finish())
    assert _observed(layered, reader) == value
    assert actual == expected


def test_front_package_function_macro_runs_as_the_front_closes(tmp_path):
    # A package initializer a front module loads joins the front, whose
    # modules close in order, so its function macro runs before the front
    # module's (CPython: 1).
    files, reader, _value, _layer = _LOAD_ORDER_CASES["front_loads_package"]
    entry = _write(tmp_path, {
        **files, "state_mac.py": _STATE_MAC,
        "zzpack/__init__.py": "from state_mac import publish_fn\n\n\n"
                              "@publish_fn\ndef marker() -> None:\n    pass\n"})
    compiler = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    compiler.compile()
    assert _observed(compiler, reader) == 1


def test_load_order_holds_within_one_layer(tmp_path):
    # The order holds within a layer: preparing `aaa` alone analyzes it, and
    # runs its class macro, before `zzz`, which CPython imports first.
    files, _reader, _value, _layer = _LOAD_ORDER_CASES["sibling_imports"]
    entry = _write(tmp_path, files)
    layered = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    layered.prepare([["aaa"]])
    layered.finish()
    assert _observed(layered, "main") == 21


def test_package_state_read_while_the_package_loads(tmp_path):
    # Accepted limit (BUGS.md#package-state-read-while-package-loads): the
    # package initializer imports `helper` after its class macro ran, so
    # CPython's `helper` sees the state; `helper` loads the package's
    # submodule while the package is still loading, and the package's
    # import of `helper` puts `helper` first, before the class macro.
    entry = _write(tmp_path, {
        **_PACKAGE_STATE,
        "zzpack/__init__.py": _PACKAGE_STATE["zzpack/__init__.py"] + "\n\nimport helper\n",
        "helper.py": "from tpy import int32\nimport zzpack.sub\n" + _OBSERVED,
        "main.py": "import zzpack\nimport helper\n\nprint(helper.observed())\n",
    })
    for split in (False, True):
        compiler = Compiler(entry, lib_dirs=list(_LIB_DIRS))
        if split:
            compiler.prepare([["helper"]])
            compiler.finish()
        else:
            compiler.compile()
        assert _observed(compiler, "helper") == 0


def test_own_class_macros_run_after_imports(tmp_path):
    # Accepted limit: a module's own class macros run after all its imports,
    # where CPython interleaves them with its statements -- CPython runs the
    # class above `import reader` first, so `reader` sees 1.
    entry = _write(tmp_path, {
        "state_mac.py": _ORDER_MAC,
        "reader.py": _READER,
        "main.py": _writer("publish") + "\n\nimport reader\n\nprint(reader.observed())\n",
    })
    for split in (False, True):
        compiler = Compiler(entry, lib_dirs=list(_LIB_DIRS))
        if split:
            compiler.prepare([["reader"]])
            compiler.finish()
        else:
            compiler.compile()
        assert _observed(compiler, "reader") == 0


# Stated limits of the load order: (files, reader, TPy's value, CPython's
# value, a layer).
_LOAD_ORDER_LIMITS = {
    # A finished package the imports force later: `D` imports `q.sub`, and
    # `q`'s initializer imports `X`, which imports `D` -- so `q` compiles
    # after `q.sub`, where CPython finishes `q` first.
    "finished_package_forced_later": ({
        "state_mac.py": _ORDER_MAC,
        "q/__init__.py": "import X\n" + _writer("first"),
        "q/sub.py": _READER,
        "X.py": "import D\n",
        "D.py": "import q.sub\n",
        "main.py": "import D\nimport q.sub\n\nprint(q.sub.observed())\n",
    }, "q.sub", 0, 1, "q.sub"),
}


@pytest.mark.parametrize("case", list(_LOAD_ORDER_LIMITS))
def test_load_order_limits(case, tmp_path):
    files, reader, value, _cpython, layer = _LOAD_ORDER_LIMITS[case]
    entry = _write(tmp_path, files)
    single = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    expected = _outputs(single, single.compile())
    assert _observed(single, reader) == value

    layered = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    layered.prepare([[layer]])
    assert _outputs(layered, layered.finish()) == expected


def test_compile_only_imports_give_no_import_order_warning(tmp_path):
    # `mac`'s `macro_deps('a')` is no import CPython runs: it imports `b`
    # first, which imports `a`, and prints 7.
    entry = _write(tmp_path, {
        "a.py": "import b\n\n\nclass Later:\n    pass\n",
        "b.py": "from a import Later\n",
        "mac.py": _MACRO_DEPS + "macro_deps('a')\n",
        "main.py": "import mac\nimport b\nimport a\nprint(7)\n",
    })
    compiler = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    modules = compiler.compile()
    assert _outputs(compiler, modules)[1] == []


def test_package_loading_a_macro_chain_back_to_itself(tmp_path):
    # `pkg/__init__.py` imports a macro module whose `macro_deps` chain
    # reaches `reader`, which loads `pkg.sub` while `pkg` is still loading:
    # `pkg.sub` compiles before its package, which the imports force.
    entry = _write(tmp_path, {
        "pkg/__init__.py": "import outer\n",
        "pkg/sub.py": "def answer() -> int:\n    return 17\n",
        "outer.py": _MACRO_DEPS + "macro_deps('inner')\n",
        "inner.py": _MACRO_DEPS + "macro_deps('reader')\n",
        "reader.py": "import pkg.sub\n",
        "main.py": "import pkg\nprint(17)\n",
    })
    single = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    expected = _outputs(single, single.compile())
    # The chain's compiled module is an import of the module importing
    # `outer`.
    assert "reader" in single._import_succ["pkg"]

    layered = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    layered.prepare([["pkg"]])
    assert _outputs(layered, layered.finish()) == expected


@pytest.mark.parametrize("roots,value", [
    ([["mac", "middle"]], 12), ([iter(["mac", "middle"])], 12),
    ("groupby", 12),
], ids=["list", "iterator", "groupby"])
def test_prepare_roots_load_as_given(roots, value, tmp_path):
    # Each layer's roots are read once, in the given order; a macro module
    # as a root loads its `macro_deps`.
    entry = _write(tmp_path, {
        "state_mac.py": _ORDER_MAC,
        "mac.py": _MACRO_DEPS + "macro_deps('writer')\n",
        "writer.py": _writer("first"),
        "middle.py": _writer("second"),
        "main.py": "import mac\nimport middle\n" + _READER + "\n\nprint(observed())\n",
    })
    single = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    expected = _outputs(single, single.compile())
    assert _observed(single, "main") == value

    layered = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    if roots == "groupby":
        # The groups share the outer iterator's input.
        roots = (group for _, group in groupby(["mac", "middle"], key=lambda _: 1))
    layered.prepare(roots)
    assert {"writer", "middle"} <= set(layered.compile_order)
    actual = _outputs(layered, layered.finish())
    assert _observed(layered, "main") == value
    assert actual == expected


@pytest.mark.parametrize("init", [_writer("first"), _MACRO_DEPS + "macro_deps('writer')\n"],
                         ids=["compiled", "macro_only"])
@pytest.mark.parametrize("main", ["import pkg.sub\n", "import pkg\nimport pkg.sub\n"],
                         ids=["child", "package_first"])
def test_package_appearing_after_its_prepared_child_is_refused(init, main, tmp_path):
    # `pkg.sub` was prepared as a namespace package's module; a
    # `pkg/__init__.py` that appears before `finish` would run first under
    # CPython, which the prepared layer did not.
    entry = _write(tmp_path, {
        "state_mac.py": _ORDER_MAC,
        "writer.py": _writer("first"),
        "pkg/sub.py": _READER,
        "main.py": main + "print(pkg.sub.observed())\n",
    })
    compiler = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    compiler.prepare([["pkg.sub"]])
    (tmp_path / "pkg" / "__init__.py").write_text(init)
    with pytest.raises(LayerReuseRefused,
                       match="makes 'pkg' the package of the prepared 'pkg.sub'"):
        compiler.finish()


def test_package_appearing_above_a_prepared_macro_import_is_refused(tmp_path):
    # `bridge` imports the macro-only `ns.mac` of a namespace package; an
    # `ns/__init__.py` that appears before `finish` would run first.
    entry = _write(tmp_path, {
        "bridge.py": "import ns.mac\n",
        "ns/mac.py": "__tpy__ = {'mod': 'macro'}\n",
        "main.py": "import bridge\n",
    })
    compiler = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    compiler.prepare([["bridge"]])
    (tmp_path / "ns" / "__init__.py").write_text("print('ns')\n")
    with pytest.raises(LayerReuseRefused,
                       match="makes 'ns' the package of the prepared 'ns.mac'"):
        compiler.finish()


def test_package_replacing_a_prepared_module_is_refused(tmp_path):
    # `p` and `p.sub` were prepared with `p` a library's plain module; a
    # `p/__init__.py` in the program's directory that appears before
    # `finish` is the `p` CPython runs (`X = 3`), not the prepared one.
    program = tmp_path / "program"
    entry = _write(program, {"main.py": "import p\nimport p.sub\nprint(p.X)\n",
                             "p/sub.py": "Y = 2\n"})
    _write(tmp_path / "lib", {"p.py": "X = 1\n"})
    compiler = Compiler(entry, lib_dirs=[tmp_path / "lib", *_LIB_DIRS])
    compiler.prepare([["p", "p.sub"]])
    (program / "p" / "__init__.py").write_text("X = 3\n")
    with pytest.raises(LayerReuseRefused,
                       match="makes 'p' the package of the prepared 'p.sub'"):
        compiler.finish()


def test_module_named_like_a_prepared_child_prefix_is_no_package(tmp_path):
    # A plain `pkg.py` beside the namespace package of the prepared
    # `pkg.sub` is no package initializer of it.
    entry = _write(tmp_path, {
        "pkg.py": "X = 1\n",
        "pkg/sub.py": "Y = 2\n",
        "main.py": "import pkg\nimport pkg.sub\nprint(pkg.X, pkg.sub.Y)\n",
    })
    single = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    expected = _outputs(single, single.compile())
    layered = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    layered.prepare([["pkg.sub"]])
    assert _outputs(layered, layered.finish()) == expected


def test_plugin_module_named_like_a_prepared_child_prefix_is_no_package(tmp_path):
    modules = {"pkg": ("pkgmod.fk", ())}
    entry = _write(tmp_path, {
        "pkgmod.fk": "",
        "pkg/sub.py": "Y = 2\n",
        "main.py": "import pkg\nimport pkg.sub\nprint(pkg.answer(), pkg.sub.Y)\n",
    })
    single = _plugin_compiler(entry, modules)
    expected = _outputs(single, single.compile())
    layered = _plugin_compiler(entry, modules)
    layered.prepare([["pkg.sub"]])
    assert _outputs(layered, layered.finish()) == expected


def test_source_entry_named_like_a_prepared_child_prefix_is_no_package(tmp_path):
    _write(tmp_path, {"ns/leaf.py": "print('leaf')\n"})
    for roots in ([], [["ns.leaf"]]):
        compiler = Compiler.from_source("import ns.leaf\nprint(7)\n", module_name="ns",
                                        lib_dirs=[tmp_path, *_LIB_DIRS])
        compiler.prepare(roots)
        assert [m.name for m in compiler.finish()][-2:] == ["ns.leaf", "ns"]


class _CountedList(list):
    """A list that counts the walks over it, the elements those walks
    visit and the elements an insert shifts."""

    def __init__(self, items=()):
        super().__init__(items)
        self.walks = self.visits = self.shifts = 0

    def __iter__(self):
        self.walks += 1
        for item in super().__iter__():
            self.visits += 1
            yield item

    def insert(self, index, item) -> None:
        self.shifts += len(self) - index
        super().insert(index, item)


class _CountedName(str):
    """A name that counts the comparisons with it."""

    compares = 0
    __hash__ = str.__hash__

    def __eq__(self, other) -> bool:
        self.compares += 1
        return str.__eq__(self, other)


class _CountingCompiler(Compiler):
    """Counts the modules discovery enters, the macro modules among them,
    the steps of the walks over what statements load (`_append_loaded`),
    and, while the imports of the module `counted` are discovered, the
    walks over its import statements and top-level statements until what
    they load is decided, the statements visited and shifted, and the
    comparisons made with the submodules its from-lists take."""

    counted = "pkg"

    def _discover_modules(self, module_name, *args, **kwargs) -> None:
        self.__dict__["entered"] = self.__dict__.get("entered", 0) + 1
        if module_name.startswith("mac") and module_name[3:].isdigit():
            self.__dict__["macros"] = self.__dict__.get("macros", 0) + 1
        super()._discover_modules(module_name, *args, **kwargs)

    def _append_loaded(self, *args, **kwargs) -> None:
        self.__dict__["load_steps"] = self.__dict__.get("load_steps", 0) + 1
        super()._append_loaded(*args, **kwargs)

    def _bind_from_list(self, *args, **kwargs) -> list[str]:
        taken = [_CountedName(name) for name in super()._bind_from_list(*args, **kwargs)]
        self.__dict__.setdefault("taken", []).extend(taken)
        return taken

    def _discover_statements(self, module_name, path, ast, *args, **kwargs) -> None:
        if module_name == self.counted:
            ast.import_records = _CountedList(ast.import_records)
            ast.top_level_stmts = _CountedList(ast.top_level_stmts)
        super()._discover_statements(module_name, path, ast, *args, **kwargs)

    # What the statements load is decided after discovery, so the counted
    # walks end there.
    def _expand_loads(self) -> None:
        super()._expand_loads()
        compiled = self.modules.get(self.counted)
        if compiled is None or not isinstance(compiled.ast.import_records, _CountedList):
            return
        ast = compiled.ast
        records, stmts = ast.import_records, ast.top_level_stmts
        self.__dict__["walks"] = (records.walks, stmts.walks)
        self.__dict__["statement_visits"] = stmts.visits
        self.__dict__["statement_shifts"] = stmts.shifts
        ast.import_records, ast.top_level_stmts = list(records), list(stmts)


_LINEAR_FORMS = ["import", "from", "relative", "macro_chain", "macro_wide",
                 "macro_package", "root_relative", "star"]


@pytest.mark.parametrize("form", _LINEAR_FORMS)
def test_discovery_and_dependency_checks_are_linear(form, tmp_path):
    # Every child of the package loads it while it is still loading; in
    # `macro_chain` the package imports the first of `n` macro modules,
    # each naming the next two in `macro_deps`; in `macro_wide` it imports
    # `n` macro modules, each naming its own module; in `macro_package` it
    # imports the `n` submodules of a macro-only package naming one module;
    # in `root_relative` the entry module's one relative from-list names
    # `n` top-level modules; in `star` one star import takes the `n`
    # submodules the `__all__` of another package lists.
    n = 400
    files = {f"pkg/s{i}.py": "x = 1\n" for i in range(n)}
    line = {"import": "import pkg.s{}\n", "from": "from pkg import s{}\n",
            "relative": "from . import s{}\n", "macro_chain": "import pkg.s{}\n",
            "macro_wide": "import mac{}\n", "macro_package": "import macpkg.s{}\n",
            "root_relative": "", "star": ""}[form]
    files["pkg/__init__.py"] = "".join(line.format(i) for i in range(n))
    macros = {"macro_chain": 40, "macro_wide": n, "macro_package": 1}.get(form, 0)
    if form == "macro_chain":
        for i in range(macros):
            deps = ", ".join(repr(f"mac{j}") for j in (i + 1, i + 2) if j < macros)
            files[f"mac{i}.py"] = _MACRO_DEPS + (f"macro_deps({deps})\n" if deps else "")
        files["pkg/__init__.py"] = "import mac0\n" + files["pkg/__init__.py"]
    if form == "macro_wide":
        for i in range(n):
            files[f"mac{i}.py"] = _MACRO_DEPS + f"macro_deps('dep{i}')\n"
            files[f"dep{i}.py"] = "x = 1\n"
    if form == "macro_package":
        files["macpkg/__init__.py"] = _MACRO_DEPS + "macro_deps('dep')\n"
        files["dep.py"] = "x = 1\n"
        files.update({f"macpkg/s{i}.py": "x = 1\n" for i in range(n)})
    if form == "star":
        files = {f"all/s{i}.py": "x = 1\n" for i in range(n)}
        files["all/__init__.py"] = f"__all__ = {[f's{i}' for i in range(n)]}\n"
        files["pkg/__init__.py"] = "from all import *\n"
    files["main.py"] = "import pkg\n"
    if form == "root_relative":
        files = {f"s{i}.py": "x = 1\n" for i in range(n)}
        files["main.py"] = "from . import " + ", ".join(f"s{i}" for i in range(n)) + "\n"
    compiler = _CountingCompiler(_write(tmp_path, files), lib_dirs=list(_LIB_DIRS))
    if form == "root_relative":
        compiler.counted = "main"
    compiler.compile()
    statements = len(compiler.modules[compiler.counted].ast.top_level_stmts)
    # Each child is entered once from `pkg` and through the package walk of
    # its own import; the dependency checks are the import edges.
    assert compiler.entered <= 3 * n + len(compiler.modules) + macros
    # Each macro module is entered once.
    assert compiler.__dict__.get("macros", 0) == (macros if form != "macro_package" else 0)
    # The import statements are walked twice -- to discover them and to
    # place their init calls -- and the top-level statements at most once,
    # to insert the init calls a statement whose module an earlier one
    # imports runs; no statement is shifted one at a time.
    assert compiler.walks[0] == 2 and compiler.walks[1] <= 1
    assert compiler.statement_visits <= statements
    assert compiler.statement_shifts == 0
    # What a statement loads is walked once per statement: no module's
    # `macro_deps` reach is materialized for each macro module.
    assert compiler.load_steps <= 4 * (n + macros) + len(compiler.modules)
    # No submodule a from-list takes is looked for among the others.
    taken = compiler.__dict__.get("taken", [])
    assert len(taken) >= (n if form in ("from", "relative", "root_relative", "star")
                          else 0)
    assert all(name.compares <= 8 for name in taken)
    edges = sum(len(compiler._import_succ[m]) for m in compiler.modules
                if m == "main" or m.startswith(("pkg", "macpkg", "s", "dep", "all")))
    # `from pkg import ...` in `pkg/__init__.py` is also an import of `pkg`;
    # a macro module's `macro_deps` modules are imports of its importer.
    assert edges == {"import": n + 1, "from": n + 2, "relative": n + 1,
                     "macro_chain": n + 1, "macro_wide": n + 1,
                     "macro_package": n + 2, "root_relative": n, "star": n + 2}[form]


def test_a_star_walks_what_all_lists(tmp_path, monkeypatch):
    asked = []
    taken = ModuleRun.taken
    monkeypatch.setattr(ModuleRun, "taken",
                        lambda self, stmt, name: asked.append(name) or taken(self, stmt, name))
    n = 50
    Compiler(_write(tmp_path, {
        "q.py": "__all__ = ['x0']\n" + "".join(f"x{i} = 1\n" for i in range(n)),
        "main.py": "from q import *\n" * n}), lib_dirs=list(_LIB_DIRS)).compile()
    assert asked.count("x0") >= n and not {f"x{i}" for i in range(1, n)} & set(asked)


class _DottedPlugin(FrontendPlugin):
    """Claims `.fk` and names `util.fk` `acme.Sandbox.util`: a dotted
    plugin-owned name whose first part is no package."""

    name = "fk"
    extensions = (".fk",)

    def parse(self, ctx: WorkspaceContext,
              module_name: str, file_path: Path) -> FrontendOutput:
        answer = Function(name="answer", return_type=NamedType(name="bool"),
                          body=(Return(value=BoolLit(value=True)),))
        return FrontendOutput(module=FrontendModule(
            qname=module_name, source_language="fk", functions=(answer,)))

    def module_name(self, search_dirs: tuple[Path, ...],
                    path: Path) -> str | None:
        return "acme.Sandbox.util"

    def resolve_module(self, search_dirs: tuple[Path, ...],
                       dotted_name: str) -> Path | None:
        if dotted_name != "acme.Sandbox.util":
            return None
        return next((d / "util.fk" for d in search_dirs
                     if (d / "util.fk").is_file()), None)


def _dotted_compiler(entry: Path) -> Compiler:
    registry = FrontendRegistry()
    registry.register(_DottedPlugin({}))
    return Compiler(entry, lib_dirs=list(_LIB_DIRS), frontend_registry=registry)


def test_plugin_name_sharing_the_entry_stem_is_no_cycle(tmp_path):
    # The entry `acme.py` is no parent package of the plugin module
    # `acme.Sandbox.util` that `bridge` imports.
    (tmp_path / "util.fk").write_text("")
    (tmp_path / "bridge.py").write_text(
        "from acme.Sandbox.util import answer\n"
        "\n"
        "\n"
        "def main() -> None:\n"
        "    print(answer())\n"
        "\n"
        "\n"
        "main()\n")
    entry = tmp_path / "acme.py"
    entry.write_text("import bridge\n")
    single = _dotted_compiler(entry)
    expected = _outputs(single, single.compile())

    layered = _dotted_compiler(entry)
    layered.prepare([["bridge"]])
    assert "bridge" in layered.compile_order and "acme" not in layered.compile_order
    actual = _outputs(layered, layered.finish())
    assert not layered._is_import_cycle(["acme"])
    assert actual == expected


def test_plugin_name_loads_no_package_of_its_prefix(tmp_path):
    # A real `acme` package beside the plugin module `acme.Sandbox.util`:
    # importing the plugin module does not run `acme/__init__.py`, so its
    # class macro runs after `bridge`, which the program imports first.
    (tmp_path / "util.fk").write_text("")
    entry = _write(tmp_path, {
        "state_mac.py": _ORDER_MAC,
        "acme/__init__.py": _writer("publish"),
        "bridge.py": "from acme.Sandbox.util import answer\n" + _READER,
        "main.py": "import bridge\nimport acme\n\nprint(bridge.observed())\n",
    })
    single = _dotted_compiler(entry)
    expected = _outputs(single, single.compile())
    assert single._discovery_finish["acme"] > single._discovery_finish["bridge"]
    assert _observed(single, "bridge") == 0

    layered = _dotted_compiler(entry)
    layered.prepare([["bridge"]])
    assert "acme" not in layered.compile_order
    actual = _outputs(layered, layered.finish())
    assert _observed(layered, "bridge") == 0
    assert actual == expected


class _ImportingPlugin(FrontendPlugin):
    """Claims `.fk` files, each named by `modules` (dotted name -> (file,
    the modules it imports, in order: a name, or (module, from-list)))."""

    name = "fk"
    extensions = (".fk",)

    def __init__(self, modules: dict[str, tuple[str, tuple[str, ...]]]):
        super().__init__({})
        self._by_name = modules

    def parse(self, ctx: WorkspaceContext,
              module_name: str, file_path: Path) -> FrontendOutput:
        answer = Function(name="answer", return_type=NamedType(name="bool"),
                          body=(Return(value=BoolLit(value=True)),))
        return FrontendOutput(module=FrontendModule(
            qname=module_name, source_language="fk", functions=(answer,),
            imports=tuple(Import(module=m) if isinstance(m, str) else
                          FromImport(module=m[0], names=tuple(
                              ImportName(original=n, local=n) for n in m[1]))
                          for m in self._by_name[module_name][1])))

    def module_name(self, search_dirs: tuple[Path, ...],
                    path: Path) -> str | None:
        return next((name for name, (file, _) in self._by_name.items()
                     if path.name == file), None)

    def resolve_module(self, search_dirs: tuple[Path, ...],
                       dotted_name: str) -> Path | None:
        if dotted_name not in self._by_name:
            return None
        file = self._by_name[dotted_name][0]
        return next((d / file for d in search_dirs if (d / file).is_file()), None)


# (files, plugin modules, CPython's value of `main.observed`, a layer that
# loads as CPython does).
_PLUGIN_CASES = {
    # `from p import sub` takes the module `p`'s function: the plugin module
    # `p.sub` loads only with `other`, after `aaa`.
    "plugin_child_of_a_module": ({
        "p.py": "def sub() -> int:\n    return 1\n",
        "zzz.py": _writer("first", "Z"),
        "aaa.py": _writer("second", "A"),
        "other.py": "from p.sub import answer\n",
        "main.py": "from p import sub\nimport aaa\nimport other\n" + _READER
                   + "\n\nprint(sub(), observed())\n",
    }, {"p.sub": ("psub.fk", ("zzz",))}, 21, "aaa"),
    # A plugin-owned `acme.Sandbox` beside a package binding `Sandbox`.
    "plugin_name_bound_by_its_prefix": ({
        "acme/__init__.py": "def Sandbox() -> int:\n    return 1\n",
        "zzz.py": _writer("first", "Z"),
        "aaa.py": _writer("second", "A"),
        "other.py": "from acme.Sandbox import answer\n",
        "main.py": "from acme import Sandbox\nimport aaa\nimport other\n" + _READER
                   + "\n\nprint(Sandbox(), observed())\n",
    }, {"acme.Sandbox": ("sandbox.fk", ("zzz",))}, 21, "aaa"),
    # A frontend module loads its imports in the order it emitted them, a
    # macro import with its `macro_deps`.
    "plugin_imports_in_emitted_order": ({
        "mac.py": _MACRO_DEPS + "macro_deps('writer')\n",
        "writer.py": _writer("first"),
        "middle.py": _writer("second"),
        "main.py": "import acme.Sandbox.util\n" + _READER + "\n\nprint(observed())\n",
    }, {"acme.Sandbox.util": ("util.fk", ("mac", "middle"))}, 12, "writer"),
    # A frontend from-list loads its submodule at its statement.
    "plugin_from_list_in_emitted_order": ({
        "pkg/__init__.py": "",
        "pkg/sub.py": _writer("first"),
        "mid.py": _writer("second"),
        "main.py": "import side\n" + _READER + "\n\nprint(observed())\n",
    }, {"side": ("side.fk", (("pkg", ("sub",)), "mid"))}, 12, "pkg.sub"),
}


def _plugin_compiler(entry: Path, modules: dict[str, tuple[str, tuple[str, ...]]]
                     ) -> Compiler:
    registry = FrontendRegistry()
    registry.register(_ImportingPlugin(modules))
    return Compiler(entry, lib_dirs=list(_LIB_DIRS), frontend_registry=registry)


@pytest.mark.parametrize("case", list(_PLUGIN_CASES))
def test_plugin_modules_follow_cpython_load_order(case, tmp_path):
    files, modules, value, layer = _PLUGIN_CASES[case]
    entry = _write(tmp_path, {"state_mac.py": _ORDER_MAC, **files,
                              **{file: "" for file, _ in modules.values()}})
    single = _plugin_compiler(entry, modules)
    expected = _outputs(single, single.compile())
    assert _observed(single, "main") == value

    layered = _plugin_compiler(entry, modules)
    layered.prepare([[layer]])
    actual = _outputs(layered, layered.finish())
    assert _observed(layered, "main") == value
    assert actual == expected


def test_plugin_child_of_a_module_loads_no_package(tmp_path):
    # `from p import sub` loads no `p.sub` (`p` is no package): the plugin
    # module, which loads `pkg.leaf` and so `pkg`, which imports `a`, is
    # loaded only by `other`.
    modules = {"p.sub": ("psub.fk", ("pkg.leaf",))}
    entry = _write(tmp_path, {
        "psub.fk": "",
        "p.py": "def sub() -> int:\n    return 1\n",
        "pkg/__init__.py": "import a\n",
        "pkg/leaf.py": "def f() -> int:\n    return 1\n",
        "a.py": "from p import sub\n",
        "other.py": "from p.sub import answer\n",
        "main.py": "import a\nimport other\n",
    })
    single = _plugin_compiler(entry, modules)
    expected = _outputs(single, single.compile())
    assert "p.sub" not in single.modules["a"].ast.user_module_imports
    assert single._discovery_finish["p.sub"] > single._discovery_finish["a"]

    layered = _plugin_compiler(entry, modules)
    layered.prepare([["a"]])
    assert _outputs(layered, layered.finish()) == expected


def _init_calls(compiler: Compiler, name: str) -> list[str]:
    """The modules whose init module `name`'s generated init calls, in
    order."""
    _header, source = compiler.generate_code_to_strings(compiler.modules[name])
    return [line.strip().removeprefix("::tpyapp::").removesuffix("::__tpy_init();")
            .replace("::", ".") for line in source.splitlines()
            if line.strip().endswith("::__tpy_init();")]


def test_plugin_init_calls_follow_emitted_order(tmp_path):
    # The frontend emits its imports without a location; their init calls
    # run in the emitted order, as CPython runs `import aa; import middle;
    # from bb import leaf`: aa, middle, bb, bb.leaf.
    modules = {"side": ("side.fk", ("aa", "middle", ("bb", ("leaf",))))}
    entry = _write(tmp_path, {
        "side.fk": "",
        "aa/__init__.py": "print('aa')\n",
        "middle.py": "print('middle')\n",
        "bb/__init__.py": "print('bb')\n",
        "bb/leaf.py": "print('leaf')\n",
        "main.py": "import side\n",
    })
    compiler = _plugin_compiler(entry, modules)
    compiler.compile()
    assert _init_calls(compiler, "side") == ["aa", "middle", "bb", "bb.leaf"]


class _ExtensionPlugin(_ImportingPlugin):
    """An `_ImportingPlugin` that resolves no name: it owns a module only
    by claiming the file the path resolver finds."""

    def module_name(self, search_dirs: tuple[Path, ...], path: Path) -> str | None:
        return None

    def resolve_module(self, search_dirs: tuple[Path, ...],
                       dotted_name: str) -> Path | None:
        return None


@pytest.mark.parametrize("claims", ["name", "file"])
def test_plugin_file_beside_a_package_name_is_no_submodule(claims, tmp_path):
    # `p/foo.fk` is a plugin's file: `from . import foo` and its absolute
    # twin take the package's `foo`, as CPython does, prepared or not.
    modules = {"p.foo": ("p/foo.fk", ())}
    entry = _write(tmp_path, {
        "p/foo.fk": "",
        "p/__init__.py": "def foo() -> int:\n    return 17\n",
        "p/use.py": "from . import foo\n\n\ndef f() -> int:\n    return foo()\n",
        "p/absolute.py": "from p import foo\n\n\ndef f() -> int:\n    return foo()\n",
        "main.py": "import p.use\nimport p.absolute\nprint(p.use.f(), p.absolute.f())\n",
    })

    def compiler() -> Compiler:
        registry = FrontendRegistry()
        registry.register((_ImportingPlugin if claims == "name" else _ExtensionPlugin)(modules))
        return Compiler(entry, lib_dirs=list(_LIB_DIRS), frontend_registry=registry)

    single = compiler()
    expected = _outputs(single, single.compile())
    assert "p.foo" not in single.modules
    assert "::tpyapp::p::foo()" in expected[2]["p.use"][1]
    layered = compiler()
    layered.prepare([["p.use"]])
    assert _outputs(layered, layered.finish()) == expected


def test_plugin_owned_name_is_resolved_before_a_file(tmp_path):
    # A plugin owns `p.foo`: `from p import foo` takes the package's `foo`
    # without asking for `p/foo.py`, so one created later leaves a prepared
    # layer reusable, and a fresh compile binds the same `foo`.
    entry = _write(tmp_path, {
        "foo.fk": "",
        "main.py": "import bridge\nprint(bridge.read())\n",
        "bridge.py": "from p import foo\n\n\ndef read() -> int:\n    return foo()\n",
        "p/__init__.py": "def foo() -> int:\n    return 17\n",
    })
    modules = {"p.foo": ("foo.fk", ())}
    layered = _plugin_compiler(entry, modules)
    layered.prepare([["bridge"]])
    assert "p.foo" not in layered.resolver.resolution_log
    (tmp_path / "p" / "foo.py").write_text("X = 44\n")
    actual = _outputs(layered, layered.finish(reuse=True))
    single = _plugin_compiler(entry, modules)
    assert _outputs(single, single.compile()) == actual
    assert "p.foo" not in single.modules["bridge"].ast.user_module_imports


@pytest.mark.parametrize("main", ["import p.child\nimport p\n", "import p\nimport p.child\n"],
                         ids=["child_first", "package_first"])
def test_plugin_owned_package_name_loads_no_initializer(main, tmp_path):
    # A plugin owns `p`; the `p/__init__.py` beside its child is no package
    # initializer of it, whichever statement loads `p` first.
    entry = _write(tmp_path, {
        "side.fk": "",
        "p/child.py": "Y = 1\n",
        "p/__init__.py": "def answer() -> int:\n    return 17\n",
        "main.py": main + "print(p.answer())\n",
    })
    compiler = _plugin_compiler(entry, {"p": ("side.fk", ())})
    compiler.compile()
    assert compiler.modules["p"].path.name == "side.fk"


def test_relative_from_list_of_a_plugin_owned_package_promotes_nothing(tmp_path):
    # `p` is plugin-owned, so `from . import answer` in `p.user` takes its
    # `answer`, as `from p import answer` does, not the file `p/answer.py`.
    files = {
        "side.fk": "",
        "p/answer.py": "print(19)\n",
        "main.py": "import p.user\n",
    }
    code = {}
    for form in (".", "p"):
        entry = _write(tmp_path / form.replace(".", "relative"), {
            **files, "p/user.py": f"from {form} import answer\nprint(answer())\n"})
        compiler = _plugin_compiler(entry, {"p": ("side.fk", ())})
        compiler.compile()
        assert "p.answer" not in compiler.modules
        code[form] = compiler.generate_code_to_strings(compiler.modules["p.user"])
    assert code["."] == code["p"]


def test_plugin_child_named_under_a_package_loads_no_initializer(tmp_path):
    # `p/leaf.fk` is claimed by its extension: `import p.leaf` neither
    # discovers nor initializes the `p/__init__.py` beside it.
    entry = _write(tmp_path, {
        "p/leaf.fk": "",
        "p/__init__.py": "print(38)\n",
        "main.py": "import p.leaf\nprint(1)\n",
    })
    registry = FrontendRegistry()
    registry.register(_ExtensionPlugin({"p.leaf": ("leaf.fk", ())}))
    compiler = Compiler(entry, lib_dirs=list(_LIB_DIRS), frontend_registry=registry)
    compiler.compile()
    assert "p" not in compiler.modules
    assert _init_calls(compiler, "main") == ["main"]


def test_plugin_owned_dotted_import_inits_no_prefix_package(tmp_path):
    # A plugin owns `d.foo` beside a real package `d`: CPython runs `d` at
    # `import d`, after `mid`.
    entry = _write(tmp_path, {
        "dfoo.fk": "",
        "d/__init__.py": "print('d')\n",
        "mid.py": "print('mid')\n",
        "prog.py": "import d.foo\nimport mid\nimport d\n",
        "main.py": "import prog\n",
    })
    compiler = _plugin_compiler(entry, {"d.foo": ("dfoo.fk", ())})
    compiler.compile()
    assert _init_calls(compiler, "prog") == ["mid", "d"]


def test_prepare_loads_a_plugin_owned_root(tmp_path):
    # A plugin-owned root of a prepared layer loads as an import of it does:
    # `zz`, which it imports, runs its class macro before `mm`'s.
    entry = _write(tmp_path, {
        "state_mac.py": _ORDER_MAC,
        "dfoo.fk": "",
        "zz.py": _writer("first", "Z"),
        "mm.py": _writer("second", "M"),
        "main.py": "import d.foo\nimport mm\n" + _READER + "\n\nprint(observed())\n",
    })
    modules = {"d.foo": ("dfoo.fk", ("zz",))}
    single = _plugin_compiler(entry, modules)
    expected = _outputs(single, single.compile())
    assert _observed(single, "main") == 12
    layered = _plugin_compiler(entry, modules)
    layered.prepare([["d.foo", "mm"]])
    assert "d.foo" in layered.compile_order
    assert _outputs(layered, layered.finish()) == expected
    # The plugin's own name for a prepared root is no path the path
    # resolver must reproduce: the unchanged directory reuses the layer.
    reused = _plugin_compiler(entry, modules)
    reused.prepare([["d.foo", "mm"]])
    assert _outputs(reused, reused.finish(reuse=True)) == expected


@pytest.mark.parametrize("bridge", ["import pkg.sub\nimport mac\n",
                                    "import mac\nimport pkg.sub\n"],
                         ids=["package_first", "macro_first"])
def test_macro_deps_import_survives_an_earlier_package_load(bridge, tmp_path):
    # `mac`'s `macro_deps('pkg')` makes `pkg` an import of every module
    # importing `mac`, also when an earlier statement loaded `pkg` as the
    # package of `pkg.sub`: `user` sees `pkg`'s class macro either way.
    entry = _write(tmp_path, {
        "state_mac.py": _ORDER_MAC,
        "mac.py": _MACRO_DEPS + "macro_deps('pkg')\n",
        "pkg/__init__.py": _writer("first"),
        "pkg/sub.py": "X = 1\n",
        "user.py": bridge + _READER,
        "main.py": "import user\nprint(user.observed())\n",
    })
    compiler = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    compiler.compile()
    assert "pkg" in compiler._import_succ["user"]
    assert _observed(compiler, "user") == 1


@pytest.mark.parametrize("main", ["import mac\nimport a\n",
                                  "import mac\nimport b\nimport a\n"],
                         ids=["macro_first", "macro_importer_first"])
def test_macro_deps_naming_its_importer_keeps_later_deps(main, tmp_path):
    # Discovering `mac` enters `a` before `writer`; `a`'s import of `mac`
    # still gets `writer` as an import, so `a` sees its class macro.
    entry = _write(tmp_path, {
        "state_mac.py": _ORDER_MAC,
        "mac.py": _MACRO_DEPS + "macro_deps('a', 'writer')\n",
        "writer.py": _writer("first"),
        "a.py": "import mac\n" + _READER,
        "b.py": "import mac\n",
        "main.py": main + "print(a.observed())\n",
    })
    for roots in (None, [["a"]]):
        compiler = Compiler(entry, lib_dirs=list(_LIB_DIRS))
        if roots is None:
            compiler.compile()
        else:
            compiler.prepare(roots)
            compiler.finish()
        assert "writer" in compiler._import_succ["a"]
        assert _observed(compiler, "a") == 1


def test_call_macro_reaches_a_later_macro_dep_of_its_importer(tmp_path):
    # `macs` names its importer `a` before `helpers`: the call `a` expands
    # to `helpers.tag(...)` resolves, as `helpers` is an import of `a`.
    entry = _write(tmp_path, {
        "macs.py": (
            "__tpy__ = {'mod': 'macro'}\n"
            "from tpyc.macro_api import call_macro, macro_deps, ast\n"
            "macro_deps('a', 'helpers')\n"
            "\n"
            "\n"
            "@call_macro\n"
            "def make_tag(ctx, label_arg, value_arg):\n"
            "    return ast.method_call(ctx.module('helpers'), 'tag',\n"
            "                           [label_arg.expr, value_arg.expr])\n"),
        "helpers.py": ("from tpy import int32\n\n\n"
                       "def tag(label: str, value: int32) -> str:\n"
                       "    return label + '=' + str(value)\n"),
        "a.py": ("from macs import make_tag\n\n\n"
                 "def f() -> str:\n"
                 "    return make_tag('x', 42)\n"),
        "main.py": "import macs\nimport a\n\nprint(a.f())\n",
    })
    compiler = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    compiler.compile()
    assert "helpers" in compiler._import_succ["a"]

@pytest.mark.parametrize("root", ["typing", "tpy"])
def test_macro_only_implicit_root_name_loads_its_macro_deps(root, tmp_path):
    # A local macro module named like an implicit root is no compiled root:
    # importing it initializes its `macro_deps` where the import runs.
    entry = _write(tmp_path, {
        f"{root}.py": _MACRO_DEPS + "macro_deps('writer')\n",
        "writer.py": "print('writer')\n",
        "main.py": f"import {root}\nprint(7)\n",
    })
    compiler = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    compiler.compile()
    assert _init_calls(compiler, "main") == ["writer", "main"]


@pytest.mark.parametrize("main,calls", [
    # `mac`'s `macro_deps` load in its place within the statement.
    ("import before, mac, after\n", ["before", "x", "y", "after"]),
    # ... and after the statements before it, in their declared order.
    ("import before\nimport mac\n", ["before", "x", "y"]),
    # A macro-only submodule still loads its compiled package.
    ("import pkg.mac\n", ["pkg"]),
    # A macro-only package's `macro_deps` load before its submodule.
    ("import macpkg.sub\n", ["x", "y", "macpkg.sub"]),
], ids=["one_statement", "statements", "macro_only_submodule", "macro_only_package"])
def test_macro_deps_init_in_load_order(main, calls, tmp_path):
    entry = _write(tmp_path, {
        "mac.py": _MACRO_DEPS + "macro_deps('x', 'y')\n",
        "pkg/__init__.py": "print('pkg')\n",
        "pkg/mac.py": "__tpy__ = {'mod': 'macro'}\n",
        "macpkg/__init__.py": _MACRO_DEPS + "macro_deps('x', 'y')\n",
        "macpkg/sub.py": "print('macpkg.sub')\n",
        **{f"{m}.py": f"print('{m}')\n" for m in ("before", "x", "y", "after")},
        "prog.py": main,
        "main.py": "import prog\n",
    })
    compiler = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    compiler.compile()
    assert _init_calls(compiler, "prog") == calls


def test_relative_from_list_keeps_an_absolute_statement_submodule(tmp_path):
    # `from .q import VAL` and `from p.q import leaf` name one module; the
    # second statement loads `p.q.leaf` (CPython prints leaf, user).
    entry = _write(tmp_path, {
        "p/__init__.py": "",
        "p/q/__init__.py": "VAL = 1\n",
        "p/q/leaf.py": "print('leaf')\n",
        "p/user.py": "from .q import VAL\nfrom p.q import leaf\nprint('user')\n",
        "main.py": "import p.user\n",
    })
    compiler = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    compiler.compile()
    assert _init_calls(compiler, "p.user") == ["p.q", "p.q.leaf"]


def test_import_cycle_spanning_layers_asserts(tmp_path):
    (tmp_path / "base.py").write_text("def one() -> int:\n    return 1\n")
    (tmp_path / "top.py").write_text("import base\n")
    entry = tmp_path / "main.py"
    entry.write_text("import top\n")
    compiler = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    compiler.prepare([["base"]])
    # An analyzed layer can only import itself or earlier layers; an edge
    # back from it to a later module would need both re-analyzed together.
    compiler.modules["base"].ast.user_module_imports["top"] = 1
    with pytest.raises(AssertionError, match="spans analysis layers"):
        compiler.finish()


def _prepared(tmp_path: Path) -> Compiler:
    template = tmp_path / "template"
    template.mkdir()
    compiler = Compiler(template / "__template__.py", lib_dirs=list(_LIB_DIRS))
    compiler.prepare()
    return compiler


def test_reuse_refuses_a_directory_satisfying_a_prepared_miss(tmp_path):
    # The implicit stdlib probes the name of an imported function as a
    # submodule, `tpy._builtins.sorted`, and misses; a namespace package in
    # the program's directory would satisfy it (`tpy` itself still resolves to
    # the stdlib: a directory without `__init__.py` is not a package).
    compiler = _prepared(tmp_path)
    assert compiler.resolver.resolution_log.get("tpy._builtins.sorted", "absent") is None
    program = tmp_path / "program"
    (program / "tpy" / "_builtins").mkdir(parents=True)
    (program / "tpy" / "_builtins" / "sorted.py").write_text("x = 1\n")
    entry = _write(program, {"main.py": "print(1)\n"})
    with pytest.raises(LayerReuseRefused,
                       match="'tpy._builtins.sorted' resolves to "
                             ".*program/tpy/_builtins/sorted.py, not nothing"):
        compiler.finish(entry, reuse=True)


def test_reuse_finishes_an_ordinary_program(tmp_path):
    compiler = _prepared(tmp_path)
    program = tmp_path / "program"
    program.mkdir()
    entry = _write(program, {"helper.py": "def one() -> int:\n    return 1\n",
                             "main.py": "import helper\n\nprint(helper.one())\n"})
    names = [m.name for m in compiler.finish(entry, reuse=True)]
    assert names[-2:] == ["helper", "main"]


def test_reuse_refuses_an_entry_named_like_a_prepared_module(tmp_path):
    compiler = _prepared(tmp_path)
    program = tmp_path / "program"
    program.mkdir()
    entry = program / "typing.py"
    entry.write_text("print(1)\n")
    with pytest.raises(LayerReuseRefused, match="named like the prepared 'typing'"):
        compiler.finish(entry, reuse=True)


def test_resolution_drift_reads_probes_under_the_new_base(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    resolver = ModuleResolver(new)
    probes = [str(old / "mymacro.py")]
    assert resolution_drift(resolver, {}, probes, recorded_base=old) is None
    (new / "mymacro.py").write_text("")
    assert resolution_drift(resolver, {}, probes, recorded_base=old) == (
        f"{new / 'mymacro.py'} exists")


def test_resolution_drift_keeps_a_resolved_module_at_its_file(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    (old / "helper.py").write_text("")
    (new / "helper.py").write_text("")
    resolver = ModuleResolver(new)
    # the same relative path under the new base is another file: its analysis is not reusable
    assert resolution_drift(resolver, {"helper": str(old / "helper.py")}, [],
                            recorded_base=old) == (
        f"'helper' resolves to {new / 'helper.py'}, not {old / 'helper.py'}")


# A module a prepared layer analyzed rebinds a name by a later import; the
# run of the imports walks it from the entry point only in the last layer.
_PREPARED_REBIND = {
    "q.py": "K = 20\n",
    "r.py": "K = 30\n",
    "relay.py": ("from q import K\nA = K\nfrom r import K\n\n\n"
                 "def show() -> None:\n    print(A, K)\n"),
    "main.py": "import relay\nrelay.show()\n",
}


def test_prepared_layer_import_rebind_is_refused(tmp_path):
    entry = _write(tmp_path, _PREPARED_REBIND)
    refusal = r"'from r import K' \(line 3\) rebinds 'K'"
    with pytest.raises(CompileError, match=refusal):
        Compiler(entry, lib_dirs=list(_LIB_DIRS)).compile()
    layered = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    layered.prepare([["relay"]])
    with pytest.raises(CompileError, match=refusal):
        layered.finish()


# In a prepared layer's import cycle, `from a import f` re-imports the `f` that
# `a`'s star import bound: judged once the star expanded, it is one object.
_PREPARED_CYCLE_STAR = {
    "origin.py": "def f() -> int:\n    return 42\n",
    "a.py": "from origin import *\nimport z\n",
    "z.py": "from origin import f\nfrom a import f\n",
    "main.py": "import z\nprint(z.f())\n",
}


def test_prepared_layer_cycle_star_reimport_is_accepted(tmp_path):
    entry = _write(tmp_path, _PREPARED_CYCLE_STAR)
    single = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    expected = _outputs(single, single.compile())
    layered = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    layered.prepare([["z"]])
    assert _outputs(layered, layered.finish()) == expected


def test_prepared_layer_cycle_star_other_object_is_refused(tmp_path):
    # As above, but `a`'s star import binds another `f`: a second definition.
    files = {**_PREPARED_CYCLE_STAR,
             "other.py": "def f() -> int:\n    return 7\n",
             "a.py": "from other import *\nimport z\n"}
    entry = _write(tmp_path, files)
    refusal = r"'from a import f' \(line 2\) rebinds 'f'"
    with pytest.raises(CompileError, match=refusal):
        Compiler(entry, lib_dirs=list(_LIB_DIRS)).compile()
    layered = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    layered.prepare([["z"]])
    with pytest.raises(CompileError, match=refusal):
        layered.finish()


def test_prepared_layer_waits_for_the_import_judgement(tmp_path):
    # `def f`, an import of another object as `f`, `def f` again: the import
    # is the first second definition, also when a layer prepared the module
    # before the run of the imports exists.
    files = {
        "relay.py": ("def f() -> int:\n    return 1\n\n"
                     "from math import ceil as f\n\n"
                     "def f() -> int:\n    return 2\n"),
        "main.py": "import relay\nprint(relay.f())\n",
    }
    entry = _write(tmp_path, files)
    refusal = r"'from math import ceil as f' \(line 4\) rebinds 'f'"
    with pytest.raises(CompileError, match=refusal):
        Compiler(entry, lib_dirs=list(_LIB_DIRS)).compile()
    layered = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    layered.prepare([["relay"]])
    with pytest.raises(CompileError, match=refusal):
        layered.finish()


@pytest.mark.parametrize("source, refusal, line", [
    # Refused as a second definition before sema, in whichever layer.
    ("from math import ceil\nfrom math import ceil\n\n"
     "def ceil(x: float) -> int:\n    return 17\n\nprint(ceil(1.0))\n",
     r"'ceil' is already defined by 'from math import ceil' on line 1", 4),
    # The second `def` waits for a judgement of the import between; a
    # prepared module has no run of the imports, so the last layer judges
    # the definition.
    ("def f() -> int:\n    return 1\n\nfrom math import ceil as f\n\n"
     "def f() -> int:\n    return 2\n\nprint(f())\n",
     r"'f' is already defined by a function on line 1", 6),
])
def test_prepared_entry_layer_judges_its_definitions(source, refusal, line, tmp_path):
    # The entry module prepared as a layer of its own leaves `finish` no
    # module to analyze: its definitions are judged all the same.
    entry = _write(tmp_path, {"main.py": source})
    layered = Compiler(entry, lib_dirs=list(_LIB_DIRS))
    with pytest.raises(CompileError, match=refusal) as caught:
        layered.prepare([["main"]])
        layered.finish()
    assert caught.value.lineno == line


_WHO = "def who() -> int:\n    return 1\n"


@pytest.mark.parametrize("files, layers, refusal", [
    # Bound only where the `if` runs; the statement never does here.
    ({"pkg/__init__.py": "if False:\n    sub = 1\n", "pkg/sub.py": _WHO,
      "relay.py": "from pkg import sub\n", "main.py": "import relay\n"},
     ("pkg", "relay", "pkg.sub"),
     "CPython may find module 'pkg.sub' here; TPy reads 'sub' as the 'sub' that 'pkg' binds"),
    ({"spare.py": _WHO, "pkg/__init__.py": "import spare as sub\n", "pkg/sub.py": _WHO,
      "relay.py": "import pkg\ndef f() -> int:\n    return pkg.sub.who()\n",
      "main.py": "import relay\nimport pkg.sub\n"},
     ("pkg", "pkg.sub"),
     "CPython may find module 'spare' here; TPy reads 'sub' as module 'pkg.sub'"),
    ({"pkg/__init__.py": "class sub:\n    class T: pass\n",
      "pkg/sub.py": "class T: pass\n", "main.py": "import pkg.sub\n"},
     ("pkg", "pkg.sub"), "'pkg' defines 'sub' and has a submodule 'pkg.sub'"),
], ids=["untaken_binding", "attribute", "definition"])
def test_a_submodule_mix_up_is_refused_in_every_split(files, layers, refusal, tmp_path):
    entry = _write(tmp_path, files)
    with pytest.raises(CompileError, match=refusal):
        Compiler(entry, lib_dirs=list(_LIB_DIRS)).compile()
    for layer in layers:
        layered = Compiler(entry, lib_dirs=list(_LIB_DIRS))
        with pytest.raises(CompileError, match=refusal):
            layered.prepare([[layer]])
            layered.finish()
