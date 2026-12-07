# Chained comparison operators: a < b < c desugars to (a < b) and (b < c)
from typing import Iterator
import asyncio
from tplib.box import Box
from tpy import int32

def test_basic() -> None:
    print(1 < 2 < 3)
    print(1 < 2 < 2)
    print(1 < 3 < 2)

def test_variables() -> None:
    x: int32 = 5
    print(int32(0) < x < int32(10))
    print(int32(0) < x < int32(5))

def test_mixed_ops() -> None:
    print(1 <= 2 < 3)
    print(1 < 2 <= 2)

def test_equality() -> None:
    print(1 == 1 == 1)
    print(1 == 1 == 2)
    print(1 != 2 != 1)
    print(1 != 2 != 2)

def test_triple() -> None:
    print(1 < 2 < 3 < 4)
    print(1 < 2 < 3 < 3)

def test_descending() -> None:
    print(3 >= 2 >= 1)
    print(3 >= 2 >= 3)

def test_short_circuit() -> None:
    x: int32 = 10
    y: int32 = 0
    # First comparison false -> second must not matter
    # (verifies && short-circuit from desugaring)
    print(5 < 3 < 100)

def test_float() -> None:
    print(1.0 < 2.5 < 3.0)
    print(1.0 < 2.5 < 2.0)

def test_in_condition() -> None:
    x: int32 = 5
    if 0 < x < 10:
        print("in range")
    else:
        print("out of range")

def test_as_expression() -> None:
    result: bool = 1 < 2 < 3
    print(result)
    print(not (1 < 2 < 3))
    print(1 < 2 < 3 and 4 < 5 < 6)

call_count: int32 = 0

def get_mid() -> int32:
    global call_count
    call_count = call_count + int32(1)
    return int32(5)

def get_high() -> int32:
    global call_count
    call_count = call_count + int32(1)
    return int32(10)

def get_top() -> int32:
    global call_count
    call_count = call_count + int32(1)
    return int32(20)

def test_single_eval() -> None:
    # Function call as intermediate -- must be evaluated exactly once
    global call_count
    call_count = int32(0)
    print(int32(0) < get_mid() < int32(10))
    print(call_count)

def test_short_circuit_operands() -> None:
    # Two function calls: a < f() < g()
    # When first comparison fails, g() must NOT be called
    global call_count
    call_count = int32(0)
    print(int32(99) < get_mid() < get_high())
    # get_mid() called (returns 5), 99 < 5 is false -> get_high() skipped
    print(call_count)
    # When first comparison passes, both are called
    call_count = int32(0)
    print(int32(0) < get_mid() < get_high())
    # get_mid() called (returns 5), 0 < 5 true -> get_high() called (returns 10), 5 < 10 true
    print(call_count)

def test_triple_short_circuit() -> None:
    # 3-pair chain with complex intermediates: a < f() < g() < h()
    # Exercises the inner wrap loop (n >= 3) in chained-compare codegen.
    global call_count
    # All pass: 0 < 5 < 10 < 20 -- all three helpers evaluate.
    call_count = int32(0)
    print(int32(0) < get_mid() < get_high() < get_top())
    print(call_count)
    # Fail at 2nd compare (get_high() < 3 is false): get_top() must skip.
    call_count = int32(0)
    print(int32(0) < get_mid() < get_high() < int32(3))
    print(call_count)
    # Fail at 1st compare (99 < 5 is false): both get_high() and get_top() skip.
    call_count = int32(0)
    print(int32(99) < get_mid() < get_high() < get_top())
    print(call_count)

test_basic()
test_variables()
test_mixed_ops()
test_equality()
test_triple()
test_descending()
test_short_circuit()
test_float()
test_in_condition()
test_as_expression()
test_single_eval()
test_short_circuit_operands()
test_triple_short_circuit()


class N:
    def __init__(self, v: int32) -> None:
        self.v = v


class P:
    def __init__(self, v: int32) -> None:
        self.v = v

    def __lt__(self, other: "P") -> bool:
        return self.v < other.v


# A middle operand is analyzed and evaluated once, for both pairs it
# belongs to: consuming it there is one consume, at every position.
def consume_middle_free() -> None:
    b = Box(N(3))
    print("free", 0 < b.take().v < 10)  # tpyc: ok


class Holder:
    def check(self) -> bool:
        b = Box(N(4))
        return 0 < b.take().v < 10  # tpyc: ok


def consume_middle_gen() -> Iterator[bool]:
    b = Box(N(5))
    yield 0 < b.take().v < 10  # tpyc: ok


async def consume_middle_async() -> bool:
    b = Box(N(6))
    return 0 < b.take().v < 3  # tpyc: ok


def consume_middle_comp() -> None:
    print("comp", [0 < Box(N(i)).take().v < 2 for i in range(3)])  # tpyc: ok


def consume_middle_try() -> None:
    b = Box(N(7))
    try:
        print("try", 0 < b.take().v < 10)  # tpyc: ok
    finally:
        print("finally")


def walrus_middle() -> None:
    # A walrus middle binds once.
    lo = P(1)
    hi = P(5)
    inside = lo < (q := P(3)) < hi  # tpyc: ok
    print("walrus", inside, q.v)
    v: int = 3000000000
    below = v > (c := 2147483648) > 0  # tpyc: ok
    print("walrus literal", below, c)


def bump_by(x: int32) -> int32:
    return x + 1


def shadow_name(_cmp_0: int32, _cmp1: int32) -> bool:
    # a held middle's temp does not shadow a parameter named like it
    return 0 < bump_by(_cmp_0) < 5 and 0 < bump_by(_cmp1) < 5  # tpyc: ok


def test_evaluated_once() -> None:
    consume_middle_free()
    print("method", Holder().check())
    print("gen", list(consume_middle_gen()))
    print("async", asyncio.run(consume_middle_async()))
    consume_middle_comp()
    consume_middle_try()
    walrus_middle()
    print("shadow", shadow_name(1, 2), shadow_name(9, 1))


test_evaluated_once()
