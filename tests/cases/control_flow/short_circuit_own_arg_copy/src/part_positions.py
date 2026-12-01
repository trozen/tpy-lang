# The same short-circuit copy at the other positions a condition takes.
import asyncio
from typing import Iterator
from tpy import Own, int32


def take(s: Own[str]) -> int32:
    return len(s)


def mk() -> str:
    return "hello"


def comprehension_if() -> None:
    s = mk()
    # A comprehension filter: the copy is made per element that reaches it.
    r = [i for i in range(3) if i > 0 and take(s) > 0]  # tpyc: ok
    print("comp_if:", len(r), s)


def generator_body() -> Iterator[int32]:
    s = mk()
    c = 0
    # Inside a generator body.
    if c < 1 and take(s) > 0:  # tpyc: ok
        c += 1
    yield c
    yield len(s)


async def async_body() -> int32:
    s = mk()
    c = 0
    # Inside an async body.
    if c < 1 and take(s) > 0:  # tpyc: ok
        c += 1
    return c + len(s)


def match_guard(v: int32) -> None:
    s = mk()
    match v:
        # A match guard.
        case 1 if v > 0 and take(s) > 0:  # tpyc: ok
            print("match_guard:", "one", s)
        case _:
            print("match_guard:", "other", s)


def truth_tested_arms(c: int32) -> None:
    s = mk() + str(c)
    # Arms with no common type are each truth-tested; only the chosen one runs.
    if take(s) if c > 0 else str(c - c):  # tpyc: ok
        print("truth_arms:", "hit", s)
    else:
        print("truth_arms:", "miss", s)


def value_and() -> None:
    s = mk()
    c = 0
    # A logical operator used as a value.
    ok = c < 1 and take(s) > 0  # tpyc: ok
    print("value_and:", ok, s)


def not_operand(c: int32) -> None:
    d: dict[str, str] = {}
    s = mk()
    # `not` over a short circuit: the copy is made where its operand runs.
    if not (c == 0 and len(d.setdefault("b", s)) > 9):  # tpyc: ok
        print("not_and:", "hit", len(d), s)
    while not (c == 0 or len(d.setdefault("w", s)) > 9):  # tpyc: ok
        print("not_or:", "hit", len(d), s)
        break


def chain_first(flag: bool) -> None:
    d: dict[str, str] = {}
    s = mk()
    # A chained comparison's first pair behind a guard, and a ternary's test.
    if flag and 0 < len(d.setdefault("s", s)) < 10:  # tpyc: ok
        print("chain_first:", "hit", d["s"])
    r = "y" if 0 < take(s) < 10 else "n"  # tpyc: ok
    print("chain_first:", len(d), r, s)


def main() -> None:
    comprehension_if()
    for v in generator_body():
        print("generator:", v)
    print("async:", asyncio.run(async_body()))
    match_guard(1)
    match_guard(2)
    truth_tested_arms(1)
    truth_tested_arms(0)
    value_and()
    not_operand(0)
    not_operand(1)
    chain_first(True)
    chain_first(False)
    needle_part(True)
    needle_part(False)
    fstring_part(True)
    fstring_part(False)
    print("last_use_part:", last_use_part(True), last_use_part(False))
    container_needle(True)
    container_needle(False)


# A membership needle and an f-string part run exactly when their parent
# does: the copy is made there, with or without a guard.
def needle_part(flag: bool) -> None:
    d: dict[str, str] = {}
    s = mk()
    # A membership needle runs whenever its membership runs.
    if len(d.setdefault("n", s)) in (5, 6):  # tpyc: ok
        print("needle:", "hit", len(d))
    # Behind a guard: the copy is made only when the guard holds.
    hit = flag and len(d.setdefault("g", s)) not in (1, 2)  # tpyc: ok
    print("needle:", hit, len(d), s)


def fstring_part(flag: bool) -> None:
    d: dict[str, str] = {}
    s = mk()
    # An f-string interpolation runs whenever its f-string runs.
    if len(f"{d.setdefault('f', s)}") > 0:  # tpyc: ok
        print("fstring:", "hit", len(d))
    # Behind a guard.
    hit = flag and len(f"<{d.setdefault('g', s)}>") > 6  # tpyc: ok
    print("fstring:", hit, len(d), s)


def last_use_part(flag: bool) -> bool:
    d: dict[str, str] = {}
    s = mk()
    # The last use of `s` moves it in: no copy.
    return flag and len(f"{d.setdefault('l', s)}") in (5, 6)  # tpyc: ok


def container_needle(flag: bool) -> None:
    d: dict[str, str] = {}
    s = mk()
    ys = [5, 6]
    # The needle of a list, set or str membership runs whenever it runs.
    a = len(d.setdefault("a", s)) in [5, 6]  # tpyc: ok
    b = flag and len(d.setdefault("b", s)) in ys  # tpyc: ok
    c = flag and len(d.setdefault("c", s)) not in {1, 2}  # tpyc: ok
    e = flag and d.setdefault("e", s) in "<hello>"  # tpyc: ok
    # A str haystack runs once too.
    g = flag and s[0] in d.setdefault("g", s)  # tpyc: ok
    print("container_needle:", a, b, c, e, g, len(d), s)
