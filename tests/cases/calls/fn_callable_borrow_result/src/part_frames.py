# fn_callable_borrow_result: a generator body and a lambda argument.
from typing import Callable, Iterator
from tpy import Fn, int32
from fixtures import Rec, pick


def walk(f: Callable[[Rec], Rec | None], xs: list[Rec]) -> Iterator[int32]:
    for x in xs:
        r = f(x)  # tpyc: ok
        if r is not None:
            r.n += 1
            yield r.n


def lend(f: Fn[[Rec], Rec | None], a: Rec) -> Rec | None:
    return f(a)


def lend_cb(f: Callable[[Rec], Rec | None], a: Rec) -> Rec | None:
    return f(a)


# generator body: each pulled result aliases the list element.
def sec_generator() -> None:
    xs = [Rec(1), Rec(2)]
    total = 0
    for n in walk(pick, xs):
        total += n
    print("generator:", total, xs[0].n, xs[1].n)


# lambda argument: `lambda q: q` hands back the argument itself.
def sec_lambda() -> None:
    a = Rec(1)
    r = lend_cb(lambda q: q, a)  # tpyc: ok
    if r is not None:
        r.n += 20
    # The warning is false: BUGS.md#fn-call-result-lists-callee-temporary.
    c = Rec(3)
    s = lend(lambda q: q, c)  # tpyc: warning(/Result borrows from temporary argument 'f'/)
    if s is not None:
        s.n += 300
    b = Rec(2)
    cb: Callable[[Rec], Rec | None] = lambda q: q  # tpyc: ok
    t = cb(b)
    if t is not None:
        t.n += 4000
    print("lambda:", a.n, c.n, b.n)


def main() -> None:
    sec_generator()
    sec_lambda()
