"""The walrus-order check: one case per join of the checker."""
from __future__ import annotations

import ast
import symtable
import textwrap
from pathlib import Path

import pytest

from tpyc import get_lib_dir
from tpyc.compiler import Compiler
from tpyc import macro_api
from tpyc.macro_api import MacroError, ast as macro_ast
from tpyc.parse import walrus_order
from tpyc.parse.nodes import ParseError
from tpyc.parse.parser import FragmentParser, Parser, check_fragment_walrus
from tpyc.parse.walrus_order import check_walrus_order_tree, python_walrus_errors

USED = "is assigned with ':=' and used in the same statement"
AGAIN = "is assigned with ':=' and assigned again in the same statement"


def _check(source: str) -> ParseError | None:
    source = textwrap.dedent(source)
    tree = ast.parse(source)
    try:
        python_walrus_errors(tree, source)
        check_walrus_order_tree(tree)
    except ParseError as e:
        return e
    return None


ORDERED = [
    ("and", "if (n := f()) > 1 and n < 5: pass"),
    ("or", "r = (n := f()) or n"),
    ("ternary", "r = n * 2 if (n := f()) > 3 else 0"),
    ("comp_filter_then_element", "r = [y for x in xs if (y := f(x)) > 0]"),
    ("comp_later_clause_reads_earlier_var", "r = [(t := x) for t2 in [1] for x in [t2]]"),
    ("with_items", "with cm((y := 1)) as a, cm(y + 1) as b: pass"),
    ("del_flat", "del a[(i := 0)], a[i]"),
    ("del_parenthesized", "del (a[(t := 0)], a[t])"),
    ("assert_test_message", "assert (m := f()) > 0, m"),
    ("match_subject_guard", """
        match (s := f()):
            case 1 if s > 0:
                pass
        """),
    ("chain_forward", "r = 0 < (x := 5) < x + 1"),
    ("chain_left_after_first_link", "r = t < 0 < (t := 5)"),
    ("walrus_value_then_store", "r = (c := c + 1) * 10"),
    ("for_iterable_then_target", "for a[i] in (i := [0]): pass"),
    ("lambda_param_then_body_store", "f(lambda t: (t := 1))"),
    ("lambda_capture_after_ternary_store", "r = (lambda: n) if (n := f()) else None"),
    ("bare_argument", "print(n := 5)"),
    ("multi_target_value_feeds_names", "x = y = (x := 5) + 1"),
    ("with_as_then_later_item", "with cm(1) as t, cm((t := 2)) as b: pass"),
    ("for_iterable_then_name", "for n in range(n := 3): pass"),
    ("match_subject_then_capture", """
        match (n := 2) + 1:
            case n:
                pass
        """),
    ("separate_statements", "t = f()\nprint(t, (u := t))"),
]


@pytest.mark.parametrize("source", [c[1] for c in ORDERED], ids=[c[0] for c in ORDERED])
def test_ordered_join_accepts(source: str) -> None:
    assert _check(source) is None


UNORDERED = [
    ("call_args", "two(t, (t := 5))", USED),
    ("operands", "k = (t := mk()).n + take(t)", USED),
    ("compare_two_operands", "r = t < (t := 5)", USED),
    ("chain_middle_reassigned", "r = 0 < t < (t := 5)", USED),
    ("chain_left_vs_first", "r = (t := 5) < t < 9", USED),
    ("aug_name", "x += (x := 1)", USED),
    ("aug_subscript", "a[i] += (i := 1)", USED),
    ("dict_comp_key_value", "r = {(k := x): k for x in xs}", USED),
    ("fstring_parts", 'print(f"{(n := len(a))} {n}")', USED),
    ("fstring_format_spec", 'print(f"{(w := 5)}{x:{w}}")', USED),
    ("slice_parts", "v = s[len(s := t):]", USED),
    ("list_elements", "r = [y := f(x), y**2]", USED),
    ("tuple_unpack_value", "a, b = (x := 7), x", USED),
    ("multi_target_subscript", "v = a[i] = (i := 2)", USED),
    ("multi_target_name_then_subscript", "t = a[(t := 1)] = 6", AGAIN),
    ("multi_target_subscript_then_name", "a[(u := 2)] = u = 5", AGAIN),
    ("two_stores", "two((t := 1), (t := 2))", AGAIN),
    ("lambda_capture_beside_store", "f(lambda: t, (t := 1))", USED),
    ("lambda_default_beside_store", "f(lambda q=t: q, (t := 1))", USED),
    ("lambda_body", "f(lambda v: (w := v) + w)", USED),
    ("comp_target_parts", "print((t := 1), [1 for a[t] in [7]])", USED),
    ("comp_beside_store", "f([(y := x) for x in xs], y)", USED),
    ("comp_clause0_iterable", "print((i := 1), [i for i in xs[:i]])", USED),
    ("chain_two_stores", "r = 0 < (t := 1) < (t := 2)", AGAIN),
    ("ann_assign_target_part", "a[i]: int32 = (i := 1)", USED),
    ("raise_from", "raise E(t := 1) from E(t)", USED),
    ("tuple_target_bind_and_part", "t, a[t := 1] = 6, 8", AGAIN),
    ("for_tuple_target_bind_and_part", "for t, a[t := 1] in xs: pass", AGAIN),
    ("starred_target_bind_and_part", "*t, a[t := 1] = 6, 8", AGAIN),
    ("nested_tuple_target_bind_and_part", "(t, u), a[t := 1] = (6, 7), 8", AGAIN),
    ("target_part_then_bind", "a[t := 1], t = 8, 6", AGAIN),
    ("comp_target_nested_scope",
     "xs = [] * ((t := 8) + sum(t for a[sum(t for t in [0])] in [1]))", USED),
    ("ann_target_parts", "a[(t := 1) + t - 1]: int", USED),
    # Names match by spelling: a lambda parameter, a lambda's own local and
    # a comprehension variable are the walrus target's variable.
    ("lambda_param_read", "f((x := 1), lambda x: x)", USED),
    ("lambda_param_only", "f((x := 1), lambda x: 1)", AGAIN),
    ("lambda_param_shadows", "f(lambda t: t, (t := 1))", USED),
    ("lambda_default_and_param", "f(lambda x=(x := 1): x)", USED),
    ("comp_var_read", "print((x := 2), [x for x in ys])", USED),
    ("comp_var_only", "print((y := 1), [1 for y in q])", AGAIN),
    ("comp_clause_var_shadows_sibling", "f((x := 1), [x for x in xs])", USED),
    ("multi_target_genexpr_binding", "a[sum(x for x in [0])] = y = (x := 5)", USED),
    ("multi_target_lambda_binding", "x = y = pick(x, lambda: (x := 1))", USED),
]


@pytest.mark.parametrize("source,message", [c[1:] for c in UNORDERED],
                         ids=[c[0] for c in UNORDERED])
def test_unordered_join_refuses(source: str, message: str) -> None:
    err = _check(source)
    assert err is not None and message in err.message


def test_private_names_are_mangled() -> None:
    assert _check("""
        class C:
            def go(self):
                print((__x := 5), _C__x)
        """) is not None
    # The lambda parameter `__x` is `_C__x` too, read beside the store.
    assert _check("""
        class C:
            def go(self):
                print(apply_fn(lambda __x: _C__x, (_C__x := 5)))
        """) is not None
    # Outside a class nothing is mangled.
    assert _check("print((__x := 5), _C__x)") is None


HEADERS = [
    ("class_decorator_and_keyword", "@deco(t)\nclass C(metaclass=m(t := 1)): pass"),
    ("except_type", "try:\n    pass\nexcept ((t := ValueError), t):\n    pass"),
    ("default", "def f(a=mark((t := 5), t)): pass"),
    ("kw_default", "def f(*, a=mark((t := 5), t)): pass"),
    ("decorator_and_default", "@deco(t)\ndef f(a=(t := 5)): pass"),
    ("class_bases", "class C(base(t), other(t := 1)): pass"),
    ("class_field", "class P:\n    field: int = mark((t := 5), t)"),
    ("method_default", "class C:\n    def f(self=mark((t := 5), t)): pass"),
]


@pytest.mark.parametrize("source", [c[1] for c in HEADERS], ids=[c[0] for c in HEADERS])
def test_headers_are_checked(source: str) -> None:
    assert _check(source) is not None


AWAIT = [
    ("with_as_name_before_awaited_item",
     "with CM(10) as t, CM((await g(t := 2)) if True else -1) as b: pass"),
    ("with_later_item", "with CM((t := 10)) as a, CM((await g(t)) if t > 5 else -1) as b: pass"),
    ("del_later_target", "del xs[(t := 1)], xs[await g(t)]"),
    ("del_later_cond_target", "del xs[(t := 1)], xs[(await g(t)) if t < 2 else 0]"),
]


@pytest.mark.parametrize("source", [c[1] for c in AWAIT], ids=[c[0] for c in AWAIT])
def test_await_in_later_item_is_unordered(source: str) -> None:
    body = "async def run():\n    " + source + "\n"
    err = _check(body)
    assert err is not None and "is assigned with ':='" in err.message


def test_annotations_are_not_checked() -> None:
    # Whether an annotation is evaluated depends on `from __future__ import
    # annotations` and type parameters, so the check leaves them out.
    assert _check("def go(self=(int32 := 3), value: int32 = 0): pass") is None
    assert _check("def go(a=(T := 1)) -> T: pass") is None


class _CountingDict(dict):
    """A map that counts every entry an iteration over it visits."""
    visits = 0

    def __iter__(self):
        for key in super().__iter__():
            _CountingDict.visits += 1
            yield key

    def keys(self):
        return list(self.__iter__())

    def items(self):
        return [(key, self[key]) for key in self.__iter__()]

    def values(self):
        return [self[key] for key in self.__iter__()]


def _visited(source: str) -> int:
    """How many map entries the check visits over `source`: the conflict
    scans and the absorbs alike."""
    original = walrus_order._Uses.__init__

    def counting_init(self: walrus_order._Uses, stores=None, reads=None, binds=None) -> None:
        original(self, _CountingDict(stores or {}), _CountingDict(reads or {}),
                 _CountingDict(binds or {}))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(walrus_order._Uses, "__init__", counting_init)
        _CountingDict.visits = 0
        check_walrus_order_tree(ast.parse(source))
    return _CountingDict.visits


def test_absorb_keeps_the_larger_maps() -> None:
    # Absorbing walks the smaller side; an entry of the earlier side wins.
    first, later = ast.Name("a"), ast.Name("a")
    small = walrus_order._Uses(reads={"a": first})
    big = walrus_order._Uses(reads={"a": later, **{f"n{i}": ast.Name(f"n{i}") for i in range(50)}})
    kept = big.reads
    small.absorb(big)
    assert small.reads is kept and small.reads["a"] is first and len(kept) == 51


def _nested_calls(n: int) -> str:
    expr = "(x0 := 0)"
    for i in range(1, n):
        expr = f"add({expr}, x{i})"
    return expr


@pytest.mark.parametrize("make", [
    lambda n: "async def f():\n    del a[(x0 := 0)], " + ", ".join(
        f"a[await g(x{i})]" for i in range(1, n)),
    lambda n: "r = (x0 := 0) + " + " + ".join(f"x{i}" for i in range(1, n)),
    lambda n: "f((x0 := 0), " + ", ".join(f"x{i}" for i in range(1, n)) + ")",
    lambda n: _nested_calls(n // 4),
], ids=["await_del", "left_nested_chain", "call_args", "nested_calls"])
def test_joins_stay_linear(make) -> None:
    # Each name is visited a bounded number of times, however many there are.
    small = _visited(make(200))
    large = _visited(make(400))
    assert large <= 2 * small + 10


GUARD = "in a guard of a 'match' whose subject reads"


@pytest.mark.parametrize("subject", [
    "s", "s.v", "s[0]", "s.v[0].w", "f(s)", "s + 1", "a[s]", "cast(int32, s)",
    "s if flag else 0",
], ids=["name", "attr", "index", "chain", "call", "computed", "index_name", "cast",
        "folded_ternary"])
def test_guard_storing_a_name_the_subject_reads_is_refused(subject: str) -> None:
    # Which subjects the lowering aliases is decided there, so every one is
    # refused (BUGS.md#match-subject-alias-under-guard-mutation).
    err = _check(f"match {subject}:\n    case 1 if (s := 2):\n        pass\n    case 2:\n        pass\n")
    assert err is not None and GUARD in err.message and err.lineno == 2


@pytest.mark.parametrize("source", [
    "match s:\n    case 1 if (t := 2):\n        pass",
    "match s:\n    case 1 if (t := 2) > 5:\n        pass\n    case 2 if t > 1:\n        pass",
    "match (s := f()):\n    case 1 if s > 0:\n        pass",
], ids=["other_name", "later_guard_reads", "guard_reads_subject_walrus"])
def test_guard_store_of_a_name_the_subject_does_not_read_is_accepted(source: str) -> None:
    assert _check(source) is None


def test_class_body_names_match_by_spelling() -> None:
    # A lambda or comprehension in a class body does not see the class's
    # names, but the check matches by spelling.
    assert _check("class C:\n    field: int = pick(lambda: t, (t := 5))") is not None
    assert _check("class C:\n    field: int = pick([t for i in xs], (t := 5))") is not None
    assert _check("class C:\n    field: int = pick(t, (t := 5))") is not None
    # The lambda's own body and a comprehension's inner parts are checked as
    # usual, and a lambda default still runs in the class body.
    assert _check("class C:\n    field: int = call(lambda t: (t := 5) + sum(t for i in [1]))") \
        is not None
    assert _check("class C:\n    def f(self=run(lambda y: pick(sum([y for _ in [1]]), (y := 5)))):"
                  " pass") is not None
    assert _check("class C:\n    field: int = pick(lambda q=t: q, (t := 5))") is not None
    # A comprehension's first iterable runs in the class body too.
    assert _check("class C:\n    field = pick([i for i in t], (t := 5))") is not None


def test_fragment_genexpr_pass_mangles_through_the_class() -> None:
    # `__x` is `_G__x` in class G, so the walrus rebinds the comprehension
    # variable: Python's own error, at the fragment's line.
    with pytest.raises(ParseError, match="cannot rebind comprehension iteration variable") as err:
        check_fragment_walrus(
            "def go(self) -> None:\n    print(sum((__x := 7) for _G__x in [3, 5]))\n", "G")
    assert err.value.lineno == 2


def test_fragment_parse_runs_the_check() -> None:
    with pytest.raises(ParseError, match=USED):
        FragmentParser.parse_fragment("two(t, (t := 5))", kind="expression")
    with pytest.raises(ParseError, match=USED):
        check_fragment_walrus("def go(self) -> None:\n    print((__x := 5), _C__x)\n", "C")


def test_await_in_first_item_stays_ordered() -> None:
    assert _check("async def run():\n    with CM(await g((t := 1))) as a, CM(t) as b: pass\n") is None


def test_error_points_at_the_use() -> None:
    err = _check("t = 0\nprint(\n    t,\n    (t := 5))\n")
    assert err is not None and err.lineno == 3 and USED in err.message
    err = _check("x = {\n    0: (t := 1),\n    (t := 2): 9,\n}\n")
    assert err is not None and err.lineno == 3 and AGAIN in err.message


def test_statement_without_walrus_is_skipped() -> None:
    assert _check("v = a[i] = i") is None


@pytest.mark.parametrize("source,refused", [
    # `global t` in a class body: the lambda and the comprehension read `t`.
    ("t = 1\nclass C:\n    global t\n    v = pick(lambda: t, (t := 5))\n", True),
    ("t = 1\nclass C:\n    global t\n    v = sum(t for _ in [1]) + (t := 5)\n", True),
    # A generic's bases in a class body read the walrus target.
    ("class A: pass\nclass O:\n    @((x := A) and (lambda c: c))\n"
     "    class C[T](x): pass\n", True),
    # A generic class's bases mangle with the class's name, its decorators
    # with the enclosing class's (none here).
    ("@((__base := A) and (lambda c: c))\nclass Foo[T](__base): pass\n", False),
    ("@((_Foo__base := A) and (lambda c: c))\nclass Foo[T](__base): pass\n", True),
], ids=["class_global_lambda", "class_global_comprehension", "generic_base_in_class",
        "generic_mangled_other", "generic_mangled_same"])
def test_verdict(source: str, refused: bool) -> None:
    assert (_check(source) is not None) is refused


PYTHON_ERRORS = [
    ("comp_iterable", "ys = [x for x in [(y := 2), 3]]",
     "cannot be used in a comprehension iterable expression"),
    ("comp_first_iterable_genexpr", "g = (x for x in (y := [1]))",
     "cannot be used in a comprehension iterable expression"),
    ("comp_later_iterable", "ys = [x for x in a for z in [(y := 2)]]",
     "cannot be used in a comprehension iterable expression"),
    ("comp_iterable_nested_element", "ys = [x for x in [(y := 2) for z in a]]",
     "cannot be used in a comprehension iterable expression"),
    ("comp_iterable_lambda", "ys = [x for x in (lambda: (y := 2))()]",
     "cannot be used in a comprehension iterable expression"),
    ("comp_rebind", "r = [(x := 1) for x in y]",
     "cannot rebind comprehension iteration variable 'x'"),
    ("comp_rebind_tuple", "r = [(x := 1) for x, y in a]",
     "cannot rebind comprehension iteration variable 'x'"),
    ("comp_rebind_outer", "r = [[(x := 1) for z in b] for x in a]",
     "cannot rebind comprehension iteration variable 'x'"),
    ("comp_inner_loop", "r = [i for i in range(5) if (j := 0) for j in range(5)]",
     "comprehension inner loop cannot rebind assignment expression target 'j'"),
    ("comp_target_part", "r = [1 for a[(t := 0)] in [1]]",
     "comprehension inner loop cannot rebind assignment expression target 't'"),
    ("comp_target_after_name", "r = [1 for t, a[(t := 1)] in [(6, 7)]]",
     "cannot rebind comprehension iteration variable 't'"),
    ("comp_target_before_name", "r = [1 for a[(t := 1)], t in [(6, 7)]]",
     "comprehension inner loop cannot rebind assignment expression target 't'"),
    ("generic_class_base", "class C[T](b(T), c(T := 1)): pass",
     "named expression cannot be used within the definition of a generic"),
    ("generic_class_keyword", "class C[T](metaclass=(y := 1)): pass",
     "named expression cannot be used within the definition of a generic"),
    ("generic_base_comprehension", "class C[T](b([(y := 1) for x in a])): pass",
     "assignment expression within a comprehension cannot be used within the definition"),
]


@pytest.mark.parametrize("source,message", [c[1:] for c in PYTHON_ERRORS],
                         ids=[c[0] for c in PYTHON_ERRORS])
def test_python_walrus_errors(source: str, message: str) -> None:
    # CPython's own compile errors for a walrus, with its message text.
    err = _check(source)
    assert err is not None and message in err.message and err.lineno == 1


@pytest.mark.parametrize("source", [
    "r = [(lambda: (x := 1)) for x in a]",
    "r = [(lambda: [(x := 1) for z in b]) for x in a]",
    "r = [i for i in b if [(j := 0) for q in c] for j in a]",
    "class C[T](b(lambda: (y := 1))): pass",
    "def f[T](a=[(y := 1) for x in a]): pass",
    "r = [(x := 1) for a.x in a]",
    "r = [1 for a[lambda: (t := 0)] in [1]]",
    "r = [1 for a[[(t := 1) for z in q]] in [1]]",
], ids=["lambda_in_comp", "lambda_then_comp", "inner_loop_of_outer",
        "generic_base_lambda", "generic_default", "attribute_target",
        "comp_target_lambda", "comp_target_comprehension"])
def test_python_accepts_these_walruses(source: str) -> None:
    assert _check(source) is None


def test_comprehension_iterable_walrus_is_refused_by_the_parser() -> None:
    with pytest.raises(ParseError, match="comprehension iterable expression") as err:
        Parser().parse("ys = [x for x in [(y := 2), 3]]\n")
    assert err.value.lineno == 1


def test_fragment_error_points_into_the_fragment() -> None:
    with pytest.raises(ParseError, match="comprehension iterable expression") as err:
        check_fragment_walrus("def go(self) -> None:\n    ys = [x for x in [(y := 2)]]\n", "G")
    assert err.value.lineno == 2


def test_fragment_nonlocal_parses() -> None:
    # The function the fragment is spliced into binds `x`.
    FragmentParser.parse_fragment(
        "def bump() -> None:\n    nonlocal x\n    x = (n := 2)\n")


def test_lambda_in_a_deferred_annotation() -> None:
    assert _check("from __future__ import annotations\n"
                  "__all__: (lambda: list[str])() = ['f']\nprint(n := 1)\n") is None


CPYTHON_ERRORS = [
    ("class_body_comprehension",
     "class C:\n    def f(self=[(y := i) for i in [1]]): pass\n", 2,
     "assignment expression within a comprehension cannot be used in a class body"),
    ("inner_loop_target_part",
     "def f(a=lambda: [1 for i in [1] if (x := 1) for a[x] in [2]]): pass\n", 1,
     "comprehension inner loop cannot rebind assignment expression target 'x'"),
    ("deferred_annotation",
     "from __future__ import annotations\n__all__: (t := list[str]) = ['main']\n", 2,
     "named expression cannot be used within an annotation"),
    ("type_alias", "type A = (x := int)\n", 1,
     "named expression cannot be used within a type alias"),
    ("type_alias_argument", "type A = list[(x := int)]\n", 1,
     "named expression cannot be used within a type alias"),
    ("typevar_bound", "def f[T: (u := int)](v: T) -> T: pass\n", 1,
     "named expression cannot be used within a TypeVar bound"),
    ("generic_annotation_comprehension", "def f[T](v: [(x := 1) for x in [2]]): pass\n", 1,
     "assignment expression cannot rebind comprehension iteration variable 'x'"),
]


@pytest.mark.parametrize("source,line,message", [c[1:] for c in CPYTHON_ERRORS],
                         ids=[c[0] for c in CPYTHON_ERRORS])
def test_cpython_walrus_errors_come_from_its_symtable(source: str, line: int,
                                                      message: str) -> None:
    err = _check(source)
    assert err is not None and err.message == message and err.lineno == line


def _running_cpython_error(source: str) -> str | None:
    try:
        symtable.symtable(source, "<module>", "exec")
    except SyntaxError as e:
        return e.msg
    return None


def test_generic_class_mangling_follows_the_running_cpython() -> None:
    # CPython 3.12.3 refuses this (the bases mangle `__x` with `Foo`), later
    # 3.12 releases accept it: the verdict is the running version's.
    source = "class Foo[T](lambda: [(__x := 1) for _Foo__x in a]): pass\n"
    expected = _running_cpython_error(source)
    err = _check(source)
    assert (err.message if err is not None else None) == expected


def test_generic_function_annotation_follows_the_running_cpython() -> None:
    # 3.12 and 3.13 say "within the definition of a generic", 3.14 "within
    # an annotation".
    source = "def f[T](a: (y := 1)): pass\n"
    expected = _running_cpython_error(source)
    assert expected is not None
    err = _check(source)
    assert err is not None and err.message == expected and err.lineno == 1


def test_cpython_error_comes_before_the_genexpr_pass() -> None:
    # A list comprehension and a generator expression get one message.
    for source in ("ys = [x for x in [(y := 2), 3]]\n", "g = sum(x for x in [(y := 2), 3])\n"):
        with pytest.raises(ParseError) as err:
            Parser().parse(source)
        assert err.value.message == ("assignment expression cannot be used in a "
                                     "comprehension iterable expression")


def test_module_raises_every_symtable_error() -> None:
    # The earlier `global` error is raised; it no longer hides the later
    # walrus error from the check.
    err = _check("t = 1\ndef f():\n    print(t)\n    global t\n"
                 "print([a for a in [(y := 2)]])\n")
    assert err is not None and err.message == "name 't' is used prior to global declaration"
    assert err.lineno == 4


def test_fragment_leaves_other_symtable_errors_alone() -> None:
    # A fragment may lack the binding its `nonlocal` names.
    check_fragment_walrus("def bump() -> None:\n    nonlocal x\n    x = (n := 2)\n")
    check_fragment_walrus("def bump(self) -> None:\n    nonlocal x\n    x = (n := 2)\n", "C")


def test_fragment_class_name_normalizing_to_a_keyword_is_checked() -> None:
    # Fullwidth `pass` normalizes to the keyword; `__x` mangles to `_pass__x`.
    with pytest.raises(ParseError, match="cannot rebind comprehension iteration variable"):
        check_fragment_walrus(
            "def go(self) -> None:\n    print([(__x := 7) for _pass__x in [3, 5]])\n",
            "\uff50\uff41\uff53\uff53")


def test_type_alias_value_is_checked() -> None:
    err = _check("type A = (lambda: (x := 1) + x)()\n")
    assert err is not None and USED in err.message
    assert _check("type A = (lambda: (x := 1))()\n") is None


def test_nested_comprehension_in_a_target_reaches_the_order_check() -> None:
    # Valid Python: the walrus is not in the clause's own target binding.
    err = _check("r = [1 for a[[(t := 1) for z in [0]][0]], t in [(9, 2)]]")
    assert err is not None and AGAIN in err.message


def test_function_fragment_is_checked_in_its_class() -> None:
    source = ("def f(self, k: list[int] = [(y := i) for i in [1]]) -> None:\n"
              "    pass\n")
    FragmentParser.parse_fragment(source)
    with pytest.raises(ParseError, match="cannot be used in a class body") as err:
        check_fragment_walrus(source, "C")
    assert err.value.lineno == 1


def test_statement_fragment_is_not_wrapped_in_a_class() -> None:
    FragmentParser.parse_fragment("y = [(z := i) for i in xs]", kind="statements")
    FragmentParser.parse_fragment(
        "def bump() -> None:\n    nonlocal x\n    x = (n := 2)\n", kind="statements")


def test_quoted_function_keeps_its_source() -> None:
    func = FragmentParser.parse_fragment("  def go(self) -> None:\n      pass\n")
    assert func.quoted_source == "def go(self) -> None:\n    pass"
    assert FragmentParser.parse_fragment("go(1)", kind="statements")[0] is not None


_MACRO = '''__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, class_macro


@class_macro
def attach(cls):
    cls.add_method(ast.quote_fun("""def go(self) -> None:
        _C__x = 1
        print((__x := 5), _C__x)
    """))
'''


def test_quoted_method_is_checked_with_its_class(tmp_path: Path) -> None:
    (tmp_path / "gen.py").write_text(_MACRO)
    entry = tmp_path / "main.py"
    entry.write_text("from gen import attach\n\n\n@attach\nclass C:\n    pass\n\n\nC().go()\n")
    with pytest.raises(Exception, match=USED):
        Compiler(entry, lib_dirs=[get_lib_dir() / "tpy"]).compile()


@pytest.mark.parametrize("source", [
    "a[len([1 for x in [0]])] = (x := 5)",
    "a[sum(1 for x in [0])] = (x := 5)",
    "a[(lambda x: 0)(0)] = (x := 5)",
    "print(len([1 for x in [0]]), (x := 5))",
], ids=["listcomp_in_target", "genexpr_in_target", "lambda_in_target", "call_twin"])
def test_binds_nested_in_a_target_meet_the_value(source: str) -> None:
    err = _check(source)
    assert err is not None and AGAIN in err.message


def test_own_target_still_takes_the_value() -> None:
    assert _check("x = a[0] = (x := 5) + 1") is None


def test_fragment_error_quotes_its_line_past_a_line_separator() -> None:
    # U+2028 inside a string literal does not end a line.
    source = 'def go(self) -> None:\n    s = "a\u2028b"\n    _C__x = 1\n    print((__x := 5), _C__x)'
    with pytest.raises(MacroError, match=r"source: `print\(\(__x := 5\), _C__x\)`"):
        with macro_api._fragment_errors(source):
            check_fragment_walrus(source, "C")


def test_empty_fragment_is_a_macro_error() -> None:
    with pytest.raises(MacroError, match="expected exactly 1 function definition"):
        macro_ast.quote_fun("")
    with pytest.raises(MacroError, match="expected a single expression"):
        macro_ast.quote_expr("   ")


def test_every_statement_with_an_expression_is_enumerated() -> None:
    checker = walrus_order._Checker(None)
    for source in ("type A = int", "x = 1", "import os"):
        stmt = ast.parse(source).body[0]
        if isinstance(stmt, ast.Import):
            with pytest.raises(AssertionError, match="unhandled statement Import"):
                checker.statement(stmt)
        else:
            checker.statement(stmt)
