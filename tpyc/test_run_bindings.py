"""`ModuleBindings`: which top-level bindings define a module-level name."""
import pytest

from tpyc.compiler import Compiler
from tpyc.parse.nodes import TpyVarDecl, VarLinkage
from tpyc.parse.parser import Parser
from tpyc.run_bindings import (
    ModuleBindings, RunBindingKind, deletion_message, reached_bindings,
    written_bindings,
)


def _bindings(src: str) -> ModuleBindings:
    return ModuleBindings(Parser().parse(src, module_name="main").run_statements)


_HEAD = "import sys\ndef f() -> int:\n    return 1\nif len(sys.argv) > 5:\n    def f() -> int:\n        return 2\n    del f\n"


def test_block_def_deleted_again_is_still_a_definition() -> None:
    b = _bindings(_HEAD)
    assert [d.def_line for d in b.definition_sites("f")] == [2, 5]
    [(first, again)] = b.redefinitions()
    assert (first.def_line, again.def_line) == (2, 5)
    assert _deleted(b) == [("f", 7, 2)]


def test_block_def_deleted_then_assigned_is_still_a_definition() -> None:
    b = _bindings(_HEAD + "    f = 3\n")
    [(first, again)] = b.redefinitions()
    assert (first.def_line, again.def_line) == (2, 5)


def test_other_arm_def_cites_the_first_def_of_the_block() -> None:
    b = _bindings(_HEAD + "else:\n    def f() -> int:\n        return 3\n")
    [(first, again)] = b.redefinitions()
    assert (first.def_line, again.def_line) == (2, 5)


_TOP_F = "def f() -> int:\n    return 1\n"


def test_break_after_the_del_ends_nothing() -> None:
    b = _bindings("for i in range(1):\n    def f() -> int:\n        return 2\n"
                  "    del f\n    break\n" + _TOP_F)
    [(first, again)] = b.redefinitions()
    assert (first.def_line, again.def_line) == (2, 6)


def test_finally_del_ends_nothing() -> None:
    b = _bindings("try:\n    def f() -> int:\n        return 2\n"
                  "finally:\n    del f\n" + _TOP_F)
    [(first, again)] = b.redefinitions()
    assert (first.def_line, again.def_line) == (2, 6)


def test_exclusive_block_defs_alone_are_not_redefinitions() -> None:
    b = _bindings("import sys\nif len(sys.argv) > 5:\n    def f() -> int:\n        return 2\n"
                  "else:\n    def f() -> int:\n        return 3\n")
    assert b.redefinitions() == []


def _deleted(b: ModuleBindings) -> list[tuple[str, int, int]]:
    """Each deleted definition: name, the `del`'s line, the definition's."""
    return [(d.name, d.def_line, first.def_line)
            for first, d in b.deleted_definitions()]


def test_del_of_a_variable_or_a_function_local_is_not_listed() -> None:
    b = _bindings("x = 1\ndel x\ndef g() -> None:\n    def f() -> None:\n"
                  "        pass\n    del f\n")
    assert _deleted(b) == []


def test_local_del_of_a_parameter_named_like_a_module_def_is_not_listed() -> None:
    b = _bindings("def f() -> int:\n    return 1\n"
                  "def g(f: int) -> None:\n    del f\n")
    assert _deleted(b) == []


def test_global_del_in_a_function_is_sema_s() -> None:
    b = _bindings("from seed import v\nclass C:\n    def m(self) -> None:\n"
                  "        def inner() -> None:\n            global v\n            del v\n"
                  "        inner()\n")
    assert _deleted(b) == []


def test_statement_deletions_keep_source_order() -> None:
    b = _bindings("if len('') > 5:\n    del b\n    del a, c\n")
    assert [d.name for d in b.deletions] == ["b", "a", "c"]


def test_del_of_an_import_is_listed() -> None:
    b = _bindings("import os\nif len(os.sep) > 5:\n    del os\n")
    assert _deleted(b) == [("os", 3, 1)]


def test_del_before_an_import_deletes_a_variable() -> None:
    b = _bindings("if True:\n    gone = 3\n    del gone\nfrom held import gone\n")
    assert _deleted(b) == []


def test_del_before_a_def_is_listed_wherever_it_stands() -> None:
    b = _bindings("i = 0\nwhile i < 2:\n    if i == 1:\n        del g\n"
                  "    def g() -> int:\n        return i\n    i += 1\n")
    assert _deleted(b) == [("g", 4, 5)]


def test_del_on_the_line_of_its_import_is_listed() -> None:
    b = _bindings("import os; del os\n")
    assert _deleted(b) == [("os", 1, 1)]


def test_del_then_alias_on_one_line_comes_first() -> None:
    b = _bindings("type A = int\ndel A; type A = str\n")
    events = sorted([*b.redefinitions(), *b.deleted_definitions()],
                    key=lambda pair: pair[1].position)
    assert [d.kind.value for _, d in events] == ["deletion", "type alias"]


def test_identical_import_right_after_is_a_repeat() -> None:
    b = _bindings("import math as m\nimport math as m\n")
    assert b.repeats_prior_import(b.of("m")[-1])


def test_star_between_identical_imports_is_not_a_repeat() -> None:
    # The star may export the name; the bindings cannot tell.
    b = _bindings("import math as m\nfrom seed import *\nimport math as m\n")
    assert not b.repeats_prior_import(b.of("m")[-1])


def test_another_import_after_a_star_is_not_a_repeat() -> None:
    b = _bindings("from seed import *\nimport math as m\nimport cmath as m\n")
    assert not b.repeats_prior_import(b.of("m")[-1])


def test_deletion_message_names_each_kind() -> None:
    for src, word in (("class C:\n    pass\ndel C\n", "a class"),
                      ("type C = int\ndel C\n", "a type alias"),
                      ("def C() -> None:\n    pass\ndel C\n", "a function"),
                      ("import C\ndel C\n", "'import C'")):
        [(first, d)] = _bindings(src).deleted_definitions()
        assert deletion_message(d.name, first) == (
            f"'C' is defined by {word} on line 1; a module-level definition "
            f"cannot be deleted in TPy")


def test_each_table_is_built_once() -> None:
    m = Parser().parse("x = 1\n", module_name="main")
    assert written_bindings(m) is written_bindings(m)
    assert reached_bindings(m) is reached_bindings(m)
    assert reached_bindings(m) is not written_bindings(m)


def test_written_table_keeps_what_sema_rewrites_and_reached_reads_it() -> None:
    m = Parser().parse("x: int = 1\n", module_name="main")
    written_bindings(m)
    [decl] = m.run_statements[0].node
    assert isinstance(decl, TpyVarDecl)
    decl.init = None
    [b] = written_bindings(m).of("x")
    assert b.kind is RunBindingKind.ASSIGNMENT
    assert reached_bindings(m).of("x") == []


def test_native_global_declaration_binds_in_both_tables() -> None:
    # Sema drops a `native_global`'s initializer once it set the linkage.
    m = Parser().parse("x: int = native_global('x')\n", module_name="main")
    written_bindings(m)
    [decl] = m.run_statements[0].node
    decl.linkage = VarLinkage.NATIVE
    decl.init = None
    for table in (written_bindings(m), reached_bindings(m)):
        [b] = table.of("x")
        assert b.kind is RunBindingKind.ASSIGNMENT


def test_written_readers_see_a_dead_arm_binding_after_sema() -> None:
    # Sema clears the dead arm: only the reached table loses `x`, and sema
    # reads the written one.
    [mod] = [m for m in Compiler.from_source("if False:\n    x = 1\n").compile()
             if m.name == "main"]
    [b] = written_bindings(mod.ast).of("x")
    assert b.kind is RunBindingKind.ASSIGNMENT and not b.certain
    assert reached_bindings(mod.ast).of("x") == []
    assert mod.analyzer.ctx.module_bindings is written_bindings(mod.ast)


def test_multi_target_rows_keep_source_order() -> None:
    b = _bindings("import sys\nc, a, b = 1, 2, 3\n"
                  "with open('p') as z, open('q') as a:\n    pass\n"
                  "match sys.argv:\n    case P(y=z, x=a):\n        pass\n")
    assert [[r.name for r in b.statement_bindings(st)]
            for st in b.statements[1:]] == [["c", "a", "b"], ["z", "a"],
                                            ["z", "a"]]


_IF_DEL = "import sys\nif len(sys.argv) > 5:\n    x = 1\n    del x\n"


def test_loop_head_walrus_deleted_in_the_body_is_held() -> None:
    # The head binds `x` again on the run that ends the loop.
    b = _bindings("def f() -> int:\n    return 0\nwhile (x := f()):\n    del x\n")
    [held] = b.of("x")
    assert held.kind is RunBindingKind.ASSIGNMENT and not held.certain


def test_variable_deleted_in_its_arm_is_not_held() -> None:
    assert _bindings(_IF_DEL).of("x") == []


def test_variable_bound_in_the_other_arm_is_held() -> None:
    [x] = _bindings(_IF_DEL + "else:\n    x = 2\n").of("x")
    assert (x.kind, x.certain) == (RunBindingKind.ASSIGNMENT, False)


def test_break_that_may_skip_the_del_keeps_the_variable_held() -> None:
    b = _bindings("def stop() -> bool:\n    return True\n"
                  "for i in range(1):\n    x = 1\n    if stop():\n"
                  "        break\n    del x\n")
    [x] = b.of("x")
    assert (x.kind, x.certain) == (RunBindingKind.ASSIGNMENT, False)


def test_native_global_in_an_if_block_binds_in_both_tables() -> None:
    m = Parser().parse("import sys\nif len(sys.argv) > 5:\n"
                       "    x: int = native_global('x')\n", module_name="main")
    written_bindings(m)
    [if_stmt] = m.run_statements[1].node
    [decl] = if_stmt.then_body
    assert isinstance(decl, TpyVarDecl)
    decl.linkage = VarLinkage.NATIVE
    decl.init = None
    for table in (written_bindings(m), reached_bindings(m)):
        [b] = table.of("x")
        assert (b.kind, b.certain) == (RunBindingKind.ASSIGNMENT, False)


@pytest.mark.parametrize("src", [
    "n = 5", "n: int = 5", "n, c = 5, 6", "c = n = 5", "c = (n := 5)", "n += 1", "del n",
    "for n in [1]: pass", "with open('x') as n: pass",
    "try: pass\nexcept KeyError as n: pass", "match C:\n    case n: pass",
    "if C == 2: n = 5", "while C == 2:\n    if C: pass\n    else: n = 5",
    "def g() -> None:\n    global n\n    n = 5\nn = 6",
])
def test_every_form_of_assignment_assigns(src: str) -> None:
    assert _bindings(src + "\n").assigns("n")


@pytest.mark.parametrize("src", [
    # An arm or an operand that never runs.
    "if False: n = 5", "if True: pass\nelse: n = 5", "while False: n = 5",
    "if False and (n := 5): pass", "c = 0 if True else (n := 5)",
    # A variable of a function or a comprehension.
    "def g() -> None:\n    n = 5", "c = [n for n in [1]]", "def g(n: int) -> None:\n    pass",
    # A definition, and a read.
    "def n() -> None:\n    pass", "class n:\n    pass", "import n", "c = n",
])
def test_what_assigns_no_name_of_the_module(src: str) -> None:
    assert not _bindings(src + "\n").assigns("n")
