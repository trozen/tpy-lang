# A @resolver_macro site becomes the plain call its resolver answers over the
# written operands: nested sites, a function or a method answer, metadata
# operands, read-only and mutating targets, and a borrowed result.
from rq import find_q, q_add, q_get, q_inc, q_tag, q_target
import part_contextual
import part_positions
import part_statements
import part_review
import part_pending
import part_typed


class Counter:
    def __init__(self, n: int) -> None:
        self.n = n

    def inc(self) -> "Counter":
        self.n += 1
        return self


def inc_int(x: int) -> int:
    return x + 1


def nested() -> None:
    a = Counter(0)
    # depth 1, 2 and 4, method answers on the same counter
    q_inc(a)  # tpyc: ok
    q_inc(q_inc(a))  # tpyc: ok
    q_inc(q_inc(q_inc(q_inc(a))))  # tpyc: ok
    print("nested method", a.n)
    i = 0
    # function answers
    print("nested function", q_inc(i), q_inc(q_inc(q_inc(q_inc(i)))))  # tpyc: ok
    # an integer literal operand
    print("literal operand", q_inc(3))  # tpyc: ok


class Bag:
    items: list[int]

    def __init__(self) -> None:
        self.items = []

    def add(self, x: int) -> None:
        self.items.append(x)


def view_case(s: str) -> int:
    v = s.strip()
    # read-only target: `v` stays a view, as under `s.find("a")`
    n = find_q("a", s)  # tpyc: ok
    return n + len(v)


def fill(b: Bag) -> None:
    # mutating target: the caller sees the write
    q_add(b, 7)  # tpyc: ok


def target(x: int) -> int:
    return x * 100


def run(target: int, x: int) -> int:
    # answers the module function `target`, not the parameter
    return q_target(x) + target  # tpyc: ok


def tag_a(x: int) -> str:
    return f"a{x}"


class P:
    def __init__(self, n: int) -> None:
        self.n = n


class Holder:
    p: P

    def __init__(self) -> None:
        self.p = P(1)

    def get(self) -> P:
        return self.p


def main() -> None:
    nested()
    print("view", view_case("  banana  "))
    b = Bag()
    fill(b)
    fill(b)
    print("mutating", b.items)
    print("target", run(7, 3))
    print("metadata", q_tag("a", 5))  # tpyc: ok
    h = Holder()
    # a borrowed reference: the write lands in the holder's field
    r = q_get(h)  # tpyc: ok
    r.n = 3
    print("borrow", h.p.n)
    part_contextual.main()
    part_positions.main()
    part_statements.main()
    part_review.main()
    part_pending.main()
    part_typed.main()


main()
