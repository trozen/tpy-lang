# The expansions a void call-macro statement takes (print, @error_return,
# setattr), a discarded non-void @error_return expansion, and the other
# non-void macro statements that keep their call path.
from dataclasses import asdict, astuple, dataclass
from typing import Any

import stmt_macros
from fixtures import Neg
from stmt_macros import invoke, send
from tpy import error_return, int32


@error_return(Neg)
def chk(n: int) -> None:
    print("chk:", n)
    if n < 0:
        raise Neg()


@error_return(Neg)
def relay(n: int) -> None:
    # a void @error_return expansion propagating out of an @error_return body
    invoke("chk", n)  # tpyc: ok
    print("er propagate: relayed", n)


@error_return(Neg)
def count(n: int32) -> int32:
    print("er staged: count", n)
    if n < 0:
        raise Neg()
    return n


@error_return(Neg)
def relay_value(n: int32) -> None:
    # a discarded non-void @error_return expansion propagating out of an
    # @error_return body
    invoke("count", n)  # tpyc: ok
    print("er propagate value: relayed", n)


@error_return(Neg)
def staged_void(n: int) -> None:
    try:
        # a void @error_return expansion raising through `finally`
        invoke("chk", n)  # tpyc: ok
    finally:
        print("er staged: void finally", n)


@error_return(Neg)
def staged_value(n: int32) -> None:
    try:
        # a discarded NON-void @error_return expansion: its raise runs
        # `finally` too, as the written-out `count(n)` does
        invoke("count", n)  # tpyc: ok
    finally:
        print("er staged: value finally", n)


class Checker:
    def __init__(self) -> None:
        pass

    @error_return(Neg)
    def chk(self, n: int) -> None:
        print("er method:", n)
        if n < 0:
            raise Neg()

    @error_return(Neg)
    def count(self, n: int32) -> int32:
        print("er method value:", n)
        if n < 0:
            raise Neg()
        return n


class Bag:
    def __init__(self) -> None:
        pass

    def __setattr__(self, name: str, value: Any) -> None:
        print("setattr:", name)

    def __delattr__(self, name: str) -> None:
        print("delattr:", name)


class Log:
    lines: list[str]

    def __init__(self) -> None:
        self.lines = []

    def poke(self, msg: str) -> None:
        self.lines.append(msg)


def push(xs: list[int32], v: int32) -> None:
    xs.append(v)


def mk(n: int32) -> int32:
    print("discard: mk", n)
    return n


@dataclass
class D:
    a: int32
    b: str


def main() -> None:
    # print, with keyword arguments
    invoke("print", "print:", 1, 2, sep="-")  # tpyc: ok
    try:
        # a discarded void @error_return call inside `try`
        invoke("chk", 1)  # tpyc: ok
        invoke("chk", -1)  # tpyc: ok
    except Neg:
        print("er discard: neg")
    ck = Checker()
    try:
        # a macro expanding to a void @error_return METHOD call, discarded
        send(ck, "chk", 1)  # tpyc: ok
        send(ck, "chk", -1)  # tpyc: ok
    except Neg:
        print("er method: neg")
    try:
        relay(2)
        relay(-3)
    except Neg:
        print("er propagate: neg")
    try:
        staged_void(-4)
    except Neg:
        print("er staged: void neg")
    try:
        staged_value(5)
        staged_value(-6)
    except Neg:
        print("er staged: value neg")
    try:
        # a discarded non-void @error_return expansion in a plain function
        invoke("count", 7)  # tpyc: ok
        invoke("count", -7)  # tpyc: ok
    except Neg:
        print("er value: neg")
    try:
        # inverse: an @error_return expansion with another in its arguments
        # keeps the call's path (the discard arm does not take it)
        invoke("count", count(10))  # tpyc: ok
    except Neg:
        print("er value: nested neg")
    try:
        # the same through a non-void @error_return METHOD
        send(ck, "count", 8)  # tpyc: ok
        send(ck, "count", -8)  # tpyc: ok
    except Neg:
        print("er method value: neg")
    try:
        relay_value(9)
        relay_value(-9)
    except Neg:
        print("er propagate value: neg")
    bag = Bag()
    # a dotted macro expanding to the setattr builtin
    stmt_macros.invoke("setattr", bag, "x", 5)  # tpyc: ok
    # a user macro spelling `bag.__setattr__(...)` itself: the general method
    # call, as written out (not the builtin setattr's narrow arm)
    n = 1
    send(bag, "__setattr__", "y", n + 1)  # tpyc: ok
    stmt_macros.send(bag, "__setattr__", "z", n + 1)  # tpyc: ok
    # the setattr builtin with a runtime name: the general method arm
    key = "w"
    stmt_macros.invoke("setattr", bag, key, 5)  # tpyc: ok
    # a dotted macro expanding to the delattr builtin
    stmt_macros.invoke("delattr", bag, "x")  # tpyc: ok
    lg = Log()
    # a macro expanding to a user method call returning None
    send(lg, "poke", "hi")  # tpyc: ok
    # the same through the dotted macro spelling
    stmt_macros.send(lg, "poke", "ho")  # tpyc: ok
    print("user method:", lg.lines)
    xs = [1]
    # a reference argument through the expansion: the caller sees the append
    invoke("push", xs, 2)  # tpyc: ok
    print("alias:", xs)
    # inverse: a non-void expansion, discarded and evaluated once
    invoke("mk", 7)  # tpyc: ok
    d = D(1, "x")
    # inverse: non-void builtin call macros discarded
    asdict(d)  # tpyc: ok
    astuple(d)  # tpyc: ok
    print("discard: done")
