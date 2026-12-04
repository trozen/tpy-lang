# Positions of a view-returning method at a `for` head (closure, `with` body,
# try/finally, match arm, @error_return body), and the head's argument and
# const verdicts: what a result that cannot borrow its arguments keeps, and
# whose access the loop var takes.
from tpy import int32, Own, Span, String, StrView, readonly, error_return, ReturnException
from fixtures import L, Rec


class Guard:
    depth: int32

    def __init__(self) -> None:
        self.depth = 0

    def __enter__(self) -> int32:
        self.depth += 1
        return self.depth

    def __exit__(self, et, ev, tb) -> None:
        self.depth -= 1


class Neg(Exception, ReturnException):
    pass


@error_return(Neg)
def checked_sum(l: L, limit: int32) -> int32:
    t = 0
    # @error_return body
    for x in l.items():  # tpyc: ok
        if x > limit:
            raise Neg()
        t += x
    return t


class Tool:
    def nums(self, tag: tuple[str, int32]) -> Own[list[int32]]:
        return [tag[1], len(tag[0])]

    def view(self, s: String) -> StrView:
        return s

    def opts(self, xs: list[Rec | None]) -> Span[Rec | None]:
        return xs


G_OPTS: list[Rec | None] = [Rec(1), None, Rec(2)]


class Holder:
    tag: int32

    def __init__(self) -> None:
        self.tag = 1

    @readonly
    def mut_opts(self) -> Span[Rec | None]:
        return G_OPTS


def pick(t: Tool) -> Tool:
    return t


def fresh() -> String:
    return String("pq")


def bump_opts(tool: Tool, xs: list[Rec | None]) -> int32:
    t = 0
    # the receiver infers const, the mutable Span result is backed by `xs`:
    # the loop var takes the result's access, not the receiver's
    for o in tool.opts(xs):  # tpyc: ok
        y = o
        if y is not None:
            y.n += 1
            t += y.n
    return t


def bump_held(h: readonly[Holder]) -> int32:
    t = 0
    # a @readonly method on a readonly receiver returning a mutable Span
    for o in h.mut_opts():  # tpyc: ok
        y = o
        if y is not None:
            y.n += 1
            t += y.n
    return t


def main() -> None:
    l = L()

    def inner() -> int32:
        t = 0
        # closure body
        for x in l.items():  # tpyc: ok
            t += x
        return t

    print("closure:", inner())
    g = Guard()
    t = 0
    with g as d:
        # `with` body
        for x in l.items():  # tpyc: ok
            t += x * d
    print("with:", t, g.depth)
    t = 0
    try:
        # try body, a finally after it
        for x in l.items():  # tpyc: ok
            t += x
    finally:
        print("finally:", t)
    k = 2
    match k:
        case 2:
            t = 0
            # match arm
            for x in l.items():  # tpyc: ok
                t += x
            print("match:", t)
        case _:
            print("match: none")
    try:
        v = checked_sum(l, 9)
        print("error_return:", v)
        v = checked_sum(l, 1)
        print("error_return:", v)
    except Neg:
        print("error_return: raised")
    tool = Tool()
    # a fresh tuple argument the owned result cannot borrow compiles
    for n in tool.nums(("seven", 7)):  # tpyc: ok
        print("owned_tuple:", n)
    out = ""
    # the kept fresh argument is seated before the receiver call runs
    # (BUGS.md#subexpression-right-to-left-eval)
    for c in pick(tool).view(fresh()):  # tpyc: ok
        out += str(c)
    print("kept_arg:", out)
    xs: list[Rec | None] = [Rec(5), None]
    first = xs[0]
    print("result_access:", bump_opts(tool, xs), first.n if first is not None else 0)
    print("readonly_recv:", bump_held(Holder()), len(G_OPTS))
