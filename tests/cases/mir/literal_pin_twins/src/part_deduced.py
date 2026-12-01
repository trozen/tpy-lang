# A str value at a deduced protocol parameter outside any pin keeps its own
# render: a generator holds a copy (`auto(s)`), a temporary is held for the
# call, a `String` and a literal rendered as a view are decay-copied.
# Regression guards for the pin's view, which only an overload set C++
# re-picks by exact type takes.
from typing import Iterator, Sized, cast
from tpy import String, StrView, Stringable, int32


def texts(x: Stringable) -> Iterator[str]:
    yield str(x)


def size(x: Sized) -> int32:
    return len(x)


def make(n: int32) -> str:
    return "ab" * n


# MIR does not yet model a generator object held in a local (a general MIR gap).
def held_by_generator() -> None:  # tpyc: mir(uncovered /unsupported local type or form/)
    s = make(2)
    it = texts(cast(StrView, s))  # subject: the generator keeps its own copy of s
    s = make(3)
    for t in it:
        print("generator:", t, s)


# MIR does not yet model a `for` over a generator call (a general MIR gap).
def temporary() -> None:  # tpyc: mir(uncovered /unsupported statement/)
    for t in texts(cast(StrView, make(1))):  # subject: the temporary is held for the call
        print("temporary:", t)


# A call to a deduced protocol parameter's generic body has no resolved
# ordinary callee for MIR to summarize (a general MIR gap); so below.
def owned_string(s: String) -> int32:  # tpyc: mir(uncovered /call needs resolved ordinary callee/)
    return size(cast(StrView, s))  # subject: a String at a Sized parameter


# Its rendered type is wrong (BUGS.md#str-literal-nul-rendered-type); the
# render it pins is right.
def nul_literal() -> int32:  # tpyc: mir(uncovered /call needs resolved ordinary callee/)
    return size(cast(StrView, "a\x00b"))  # subject: a literal rendered as a view keeps its decay copy


def main() -> None:
    held_by_generator()
    temporary()
    print("owned:", owned_string(String("hello")))
    print("nul:", nul_literal())
