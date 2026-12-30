# A native function may take over an `int`, too, one that is saved before the call included, but not
# the variable that a loop counts in: the loop still adds to that one.
from tpy import *
from tpy.extern import native


# By value: a variable that is handed over is empty afterwards. What a protocol asks for may be an
# `int`.
@native(cpp_template='::tpy::BigInt({0})', transient=True, result={"n": "adopts"})
def taken(n: readonly[Equatable]) -> int: ...


# Both operands, by value.
@native(cpp_template='[](::tpy::BigInt a, ::tpy::BigInt b) {{ return a + b; }}(::tpy::BigInt({0}), ::tpy::BigInt({1}))', transient=True, result={"a": "adopts", "b": "adopts"})
def both_taken(a: readonly[Equatable], b: readonly[Equatable]) -> int: ...


def in_its_variable(n: int):
    for i in range(n, n + 3):
        print(taken(i))


def apart(n: int):
    for i in range(n, n + 3):
        print(taken(i))
        # Stored to, so that the loop counts apart.
        i = n


def a_local(n: int):
    k = n + 1
    print(taken(k))


def a_saved_one(n: int):
    t = n + 1
    # The sum reads `t`, so it is worked out before `t` is handed over, and is handed over itself.
    print(both_taken(t, t + n))


def counters():
    print("counters")
    # Small numbers are inside the variable, large ones are not.
    in_its_variable(2)
    in_its_variable(10 ** 20)
    apart(10 ** 20)
    a_local(10 ** 20)
    a_saved_one(10 ** 20)
