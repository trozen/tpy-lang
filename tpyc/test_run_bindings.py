"""`ModuleBindings`: which top-level bindings define a module-level name."""
from tpyc.parse.parser import Parser
from tpyc.run_bindings import (ModuleBindings, deletion_message,
                                statement_deletions)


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
    stmts = Parser().parse("if len('') > 5:\n    del b\n    del a, c\n",
                           module_name="main").run_statements
    [stmt] = [s for s in stmts if isinstance(s.node, list)]
    assert [d.name for d in statement_deletions(0, stmt)] == ["b", "a", "c"]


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
