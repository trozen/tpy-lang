"""What the analysis answers about numbers of the type `int`: which variable looks at one that
another holds, and what is saved because the call itself may change it."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from analyze_samples import ANY, PURE, both, effects, less, native
from thir_samples import I32, call, func, num, op, read
from tpy_analyze import analyze, summarize
from tpy_analyze.saves import may_be_shared
from tpy_mir import Gaps, Invoke, Keep, MirResult, Storage
from tpy_thir import (
    BigInt, Block, Call, Change, Choose, Continue, Convert, Count, ExprStmt, Failure, Float,
    ForEach, FuncId, FunctionDecl, Global, GlobalDecl, If, Local, LocalDecl, Module,
    ParamDecl, Path, Program, Read, Return, Stmt, Store, Type, Value, While, check, index_of,
    number, to_text, walk,
)

BIG = BigInt()
G, H, K = (Global("main", None, n) for n in "GHK")
VIEW, OWN = Storage.VIEW, Storage.OWN


def big(n: int) -> Value:
    return num(n, BIG)


def takes(name: str, *params: str, body: tuple[Stmt, ...] | None = None) -> FunctionDecl:
    return func(name, *((p, BIG) for p in params), result=BIG,
                body=body if body is not None else (Return(read(params[0])),))


# Writes G and still needs its parameter; calls one that does; changes nothing.
SETS = takes("sets", "n", body=(Store(G, big(5)), Return(read("n"))))
THROUGH = takes("through", "n", body=(Return(call(SETS.id, big(1), gives=BIG)),))
KEEPS = takes("keeps", "n")
READS = takes("reads", "n", body=(Return(Read(G)),))
TWO = takes("two", "a", "b", body=(Return(call(SETS.id, read("b"), gives=BIG)),))
PLAIN = takes("plain", "a", "b")
# Of the library: one that may do anything, one that says what it writes, one that does nothing.
# What the last gives may be the number of a variable, that of its parameter or another.
UNKNOWN, WRITES, QUIET = (
    replace(native(name, e), params=(ParamDecl("n", BIG),), result=BIG) for name, e in (
        ("unknown", ANY.native.effects),
        ("writes", effects(writes=frozenset({(Path(G), Change.REPLACES)}))),
        ("quiet", effects())))
FUNCTIONS = (ANY, PURE, SETS, THROUGH, KEEPS, READS, TWO, PLAIN, UNKNOWN, WRITES, QUIET)


def of(f: FunctionDecl, *args: Value, order: tuple[int, ...] | None = None) -> Call:
    return replace(call(f.id, *args, gives=f.result), order=order)


def add(a: Value, b: Value) -> Value:
    return op("add", a, b, type=BIG)


def f(*body: Stmt, result: Type = BIG, **locals: Type) -> FunctionDecl:
    """`n` is a parameter."""
    got = func("f", ("n", BIG), ("k", I32), result=result, body=body)
    return replace(got, locals=tuple(
        LocalDecl(name, t) for name, t in locals.items()))


def analyzed(fn: FunctionDecl) -> tuple[Program, Any, MirResult]:
    program = Program((Module("lib"), Module("main")), tuple(
        number(g, lambda n: 7) if g.native is None else g for g in (*FUNCTIONS, fn)), (), (),
        (GlobalDecl(G, BIG), GlobalDecl(H, BIG), GlobalDecl(K, BIG, final=True, value=big(7))),
        "main")
    assert check(program) == ()
    [numbered] = [g for g in program.functions if g.id == fn.id]
    return program, numbered, analyze(program).results[fn.id]


# --------------------------------------------------------------- what is saved

def saved(v: Value) -> list[str]:
    """The operands of `return v` that run before the rest. Each is a copy of its own."""
    program, fn, r = analyzed(f(Return(v)))
    values = {n.number: n for n in walk(fn.statements) if isinstance(n, Value)}
    operands = r.saves[fn.statements[0].number].operands
    for n, keep in operands:
        assert keep is (Keep.OWN if _is_big(values[n]) else Keep.VALUE)
    return [to_text(values[n], program, fn).split(" ", 1)[1] for n, _ in operands]


def _is_big(v: Value) -> bool:
    return isinstance(v, Read) or getattr(v, "type", None) == BIG


@pytest.mark.parametrize("v, first", [
    # The call changes the variable while its parameter looks at it.
    (of(SETS, Read(G)), ["read @G"]),
    (of(THROUGH, Read(G)), ["read @G"]),
    (of(UNKNOWN, Read(G)), ["read @G"]),
    (of(WRITES, Read(G)), ["read @G"]),
    (of(TWO, Read(G), Read(G)), ["read @G", "read @G"]),
    # It does not.
    (of(SETS, Read(H)), []),
    (of(KEEPS, Read(G)), []),
    (of(READS, Read(G)), []),
    (of(QUIET, Read(G)), []),
    # What no call can change, or is new.
    (of(SETS, read("n")), []),
    (of(SETS, big(3)), []),
    # So also a call that does not say what it does.
    (of(UNKNOWN, Read(K)), []),
    (of(PLAIN, Read(K), of(UNKNOWN, big(1))), []),
    (of(SETS, add(Read(G), big(1))), []),
    (of(SETS, Convert(read("k"), BIG)), []),
    (of(SETS, of(READS, big(1))), []),
    # What a native function gives may be what a variable holds, not a new number.
    (of(SETS, of(QUIET, Read(G))), ["call quiet(#0 read @G)"]),
    (of(SETS, of(QUIET, of(QUIET, Read(G)))), ["call quiet(#1 call quiet(#0 read @G))"]),
    (of(SETS, of(UNKNOWN, big(1))), ["call unknown(#0 1:int)"]),
    (of(SETS, of(QUIET, Read(H))), []),
    (of(SETS, of(QUIET, read("n"))), []),
    (of(READS, of(QUIET, Read(G))), []),
    (of(READS, of(UNKNOWN, big(1))), []),
    (of(SETS, add(of(QUIET, Read(G)), big(1))), []),
    # An operation changes nothing.
    (add(Read(G), Read(G)), []),
    # Another argument changes it, whatever the call does.
    (of(PLAIN, Read(G), of(SETS, big(1))), ["read @G"]),
    (of(PLAIN, of(SETS, big(1)), Read(G)), ["call sets(#0 1:int)"]),
    # What runs before one that is saved is saved, too, in the order they run.
    (of(TWO, of(SETS, big(1)), Read(G)), ["call sets(#0 1:int)", "read @G"]),
    (of(TWO, Read(G), of(SETS, big(1)), order=(1, 0)), ["call sets(#1 1:int)", "read @G"]),
    (of(TWO, of(KEEPS, big(1)), Read(G)), ["read @G"]),
    # Inside an operand it is saved at the start of the statement.
    (add(of(SETS, big(1)), of(SETS, Read(G))), ["call sets(#0 1:int)", "read @G"]),
])
def test_an_argument_that_the_call_may_change_is_saved(v: Value, first: list[str]) -> None:
    assert saved(v) == first


def test_what_may_be_the_number_of_a_variable() -> None:
    index = index_of(analyzed(f(Return(big(0))))[0])
    # A block without statements prints as its value alone.
    for v in (Read(G), read("n"), of(QUIET, big(1)), Block((), Read(G))):
        assert may_be_shared(index, v)
    for v in (big(1), add(Read(G), big(1)), Convert(read("k"), BIG), of(KEEPS, Read(G))):
        assert not may_be_shared(index, v)
    # No guess about one without a rule.
    with pytest.raises(TypeError, match="nothing says whether"):
        may_be_shared(index, Choose(less(big(1), big(2)), big(1), big(2)))


def test_a_number_of_fixed_size_is_given_by_value() -> None:
    """The call may change the variable as it likes."""
    g = Global("main", None, "K")
    fn = number(f(Return(add(big(1), Convert(of(ANY, Read(g)), BIG)))))
    program = Program((Module("lib"), Module("main")), (ANY, fn), (), (), (GlobalDecl(g, I32),),
                      "main")
    assert check(program) == ()
    assert [s.operands for s in analyze(program).results[fn.id].saves.values()] == [()]


def test_two_unknown_calls_may_share_what_is_no_variable_of_the_program() -> None:
    lets = takes("lets", "n", body=(ExprStmt(of(UNKNOWN, big(1))), Return(read("n"))))

    def found(v: Value) -> int:
        """How many operands of `return v` are saved."""
        fn = number(f(Return(v)))
        program = Program((Module("lib"), Module("main")), (
            UNKNOWN, QUIET, number(lets), number(KEEPS), fn), (), (), (), "main")
        assert check(program) == ()
        return sum(len(s.operands) for s in analyze(program).results[fn.id].saves.values())

    assert found(of(lets, of(UNKNOWN, big(1)))) == 1
    assert found(of(lets, of(QUIET, of(UNKNOWN, big(1))))) == 1
    # Changes nothing; gives what is known; gives a new number.
    assert found(of(KEEPS, of(UNKNOWN, big(1)))) == 0
    assert found(of(lets, of(QUIET, read("n")))) == 0
    assert found(of(lets, of(lets, big(1)))) == 0


def test_a_quotient_that_may_be_too_large_runs_first() -> None:
    f64 = Float()
    say = replace(ANY, id=FuncId("lib", None, "say"), result=f64)
    pair = func("pair", ("a", f64), ("b", f64), result=f64, body=(Return(read("a")),))

    def found(checks: tuple[str, ...]) -> MirResult:
        fn = number(f(Return(call(pair.id, op("truediv", read("n"), big(3), type=f64,
                                              checks=checks),
                                  call(say.id, num(1), gives=f64), gives=f64)), result=f64))
        program = Program((Module("lib"), Module("main")), (say, number(pair), fn), (), (), (),
                          "main")
        assert check(program) == ()
        return analyze(program).results[fn.id]

    # The call writes something out, which nobody may see if the quotient fails.
    r = found(("overflow",))
    [(operand, keep)] = next(iter(r.saves.values())).operands
    assert keep is Keep.VALUE and r.fails[operand] == {Failure.CHECK}
    assert next(iter(found(()).saves.values())).operands == ()


def test_a_function_can_fail_as_its_quotient_does() -> None:
    fn = f(Return(op("truediv", read("n"), big(3), type=Float(), checks=("overflow",))),
           result=Float())
    assert summarize(analyzed(fn)[0])[fn.id].effects.fails == {Failure.CHECK}


def test_a_right_side_that_may_not_run_saves_its_own() -> None:
    v = both(less(Read(G), big(1)), less(of(SETS, Read(G)), big(2)))
    _, fn, r = analyzed(f(If(v, ()), Return(big(0))))
    cond = fn.statements[0].cond
    assert r.saves[cond.number].operands == ()
    assert r.saves[cond.b.number].operands == ((cond.b.args[0].args[0].number, Keep.OWN),)


# ----------------------------------------------------- which variable has its own

def held(*body: Stmt, **locals: Type) -> dict[str, Storage]:
    _, _, r = analyzed(f(*body, Return(big(0)), **locals))
    return dict(r.storage)


A, B, C = Local("a"), Local("b"), Local("c")
SOME = less(read("k"), num(1))
NEW = Store(A, add(read("n"), big(1)))
SECOND = Store(B, read("a"))


def test_only_an_int_has_an_answer() -> None:
    assert held(Store(A, num(1)), a=I32) == {"n": VIEW}


def test_a_parameter_has_its_own_where_it_is_stored_to() -> None:
    n = Local("n")
    assert held() == {"n": VIEW}
    assert held(Store(n, big(1))) == {"n": OWN}
    assert held(While(SOME, (If(SOME, (), (Store(n, read("n")),)),))) == {"n": OWN}


@pytest.mark.parametrize("body, b", [
    # A parameter.
    ((Store(B, read("n")),), VIEW),
    ((Store(B, read("n")), Store(Local("n"), big(1))), OWN),
    # Another local.
    ((NEW, SECOND), VIEW),
    ((NEW, SECOND, NEW), OWN),
    ((NEW, While(SOME, (SECOND,))), VIEW),
    ((While(SOME, (NEW, SECOND)),), VIEW),
    # Declared around the loop, but stored to before each read of it.
    ((While(SOME, (NEW, SECOND)), ExprStmt(read("a"))), VIEW),
    # How often it is stored to before does not matter, nor in the round of a loop.
    ((If(SOME, (NEW,), (NEW,)), SECOND), VIEW),
    ((NEW, NEW, SECOND), VIEW),
    ((NEW, While(SOME, (NEW, SECOND, ExprStmt(read("b"))))), VIEW),
    ((Store(Local("n"), big(1)), Store(B, read("n"))), VIEW),
    # After it in the same list.
    ((NEW, While(SOME, (SECOND, NEW, ExprStmt(read("b"))))), OWN),
    ((NEW, While(SOME, (SECOND, ExprStmt(read("b")), NEW))), OWN),
    # After it further out, where the local is gone.
    ((NEW, While(SOME, (While(SOME, (SECOND,)), NEW))), VIEW),
    ((NEW, If(SOME, (SECOND,)), NEW), VIEW),
    ((While(less(of(SETS, big(1)), big(2)), (Store(B, Read(G)),)),), VIEW),
    # In a list inside it, or in a later round, while it lives.
    ((NEW, SECOND, If(SOME, (NEW,))), OWN),
    ((NEW, SECOND, While(SOME, (ExprStmt(read("b")), NEW))), OWN),
    ((Store(B, Read(G)), While(SOME, (If(SOME, (), (Store(G, big(1)),)),))), OWN),
    ((Store(B, Read(G)), ExprStmt(Block((Store(G, big(1)),), num(1)))), OWN),
    # In a block, whose value is part of what comes after.
    ((ExprStmt(Block((Store(B, Read(G)),), read("b"))),), VIEW),
    ((ExprStmt(Block((Store(B, Read(G)),), add(of(SETS, big(1)), read("b")))),), OWN),
    # Stored to twice itself, or not where it is declared.
    ((NEW, SECOND, SECOND), OWN),
    ((NEW, If(SOME, (SECOND,), (Store(B, read("n")),)), ExprStmt(read("b"))), OWN),
    ((NEW, If(SOME, (SECOND,)), ExprStmt(read("b"))), OWN),
    # A variable of the module.
    ((Store(B, Read(G)),), VIEW),
    ((Store(B, Read(G)), Store(H, big(1))), VIEW),
    ((Store(B, Read(G)), Store(G, big(1))), OWN),
    ((Store(G, big(1)), Store(B, Read(G))), VIEW),
    ((Store(B, Read(G)), ExprStmt(of(KEEPS, big(1)))), VIEW),
    ((Store(B, Read(G)), ExprStmt(of(THROUGH, big(1)))), OWN),
    ((Store(B, Read(G)), ExprStmt(of(ANY, num(1)))), OWN),
    # Anything else is new.
    ((Store(B, big(1)),), OWN),
    ((Store(B, add(read("n"), big(1))),), OWN),
    ((Store(B, of(KEEPS, read("n"))),), OWN),
    ((Store(B, Block((), read("n"))),), OWN),
])
def test_a_local_looks_at_what_stays(body: tuple[Stmt, ...], b: Storage) -> None:
    names = {n.place.name for s in body for n in walk((s,))
             if isinstance(n, Store) and isinstance(n.place, Local)} - {"n"}
    assert held(*body, **dict.fromkeys(names, BIG))["b"] is b


def loop(*body: Stmt, start: Value = big(0), stop: Value = big(9), step: Value = big(1),
         over: str = "a") -> ForEach:
    return ForEach(Local(over), Count(start, stop, step), body)


def test_the_variable_of_a_loop_has_its_own() -> None:
    """Each round stores to it, beside what the body does."""
    assert held(loop(), a=BIG) == {"n": VIEW, "a": OWN}
    assert held(loop(Store(A, read("n"))), a=BIG) == {"n": VIEW, "a": OWN}
    assert held(loop(Store(A, Read(G))), a=BIG) == {"n": VIEW, "a": OWN}
    assert held(loop(over="n")) == {"n": OWN}


@pytest.mark.parametrize("body, b", [
    # It goes on only after the body, whichever way that ends.
    ((loop(SECOND, ExprStmt(read("b"))),), VIEW),
    ((loop(SECOND, If(SOME, (Continue(),)), ExprStmt(read("b"))),), VIEW),
    ((loop(NEW, SECOND),), VIEW),
    ((loop(SECOND, NEW, ExprStmt(read("b"))),), OWN),
    ((loop(SECOND), ExprStmt(read("a"))), VIEW),
    ((loop(SECOND), ExprStmt(read("b"))), OWN),
    # A loop writes its variable, also further in.
    ((NEW, SECOND, loop(), ExprStmt(read("b"))), OWN),
    ((NEW, SECOND, If(SOME, (loop(),))), OWN),
    ((loop(SECOND, loop()),), OWN),
    ((NEW, loop(), SECOND), VIEW),
    ((Store(B, read("n")), loop(over="n")), OWN),
])
def test_a_local_that_looks_at_the_variable_of_a_loop(body: tuple[Stmt, ...],
                                                      b: Storage) -> None:
    assert held(*body, a=BIG, b=BIG)["b"] is b


def test_the_next_number_never_fails() -> None:
    """Also by a step at which one of fixed size may."""
    fn = f(loop(step=big(3)), Return(big(0)), a=BIG)
    program, numbered, _ = analyzed(fn)
    body = next(b for b in analyze(program).bodies if b.function == numbered.id)
    ends = [b.end for b in body.blocks]
    assert not any(isinstance(e, Invoke) for e in ends)


def test_a_second_name_of_a_second_name() -> None:
    assert held(NEW, SECOND, Store(C, read("b")), a=BIG, b=BIG, c=BIG) == {
        "n": VIEW, "a": OWN, "b": VIEW, "c": VIEW}
    # `b` has its own, and nothing changes that.
    assert held(NEW, SECOND, Store(C, read("b")), NEW, a=BIG, b=BIG, c=BIG) == {
        "n": VIEW, "a": OWN, "b": OWN, "c": VIEW}


def test_a_local_that_nothing_names_has_an_answer() -> None:
    assert held(a=BIG) == {"n": VIEW, "a": OWN}


# ---------------------------------------------------------- what has no answer

def told(fn: FunctionDecl) -> list[tuple[int | None, str]]:
    with pytest.raises(Gaps) as e:
        analyzed(fn)
    return [(g.line, g.what) for g in e.value.found]


def test_a_shift_is_an_error() -> None:
    shift = op("shl", read("n"), read("n"), type=BIG, checks=("range",))
    assert told(f(ExprStmt(shift), Return(big(0)))) == [(7, "the operator <<")]
