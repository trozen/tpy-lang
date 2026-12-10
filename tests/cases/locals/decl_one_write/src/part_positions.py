# A borrow declaration only the reassignment's plan admits, at each sibling
# position (constructor, nested def, closure, try, match, with, @error_return).
from __future__ import annotations
from tpy import int32, error_return, ReturnException
from fixtures import P, H


class Bad(Exception, ReturnException):
    pass


class Ctor:
    seen: int32

    def __init__(self, h: H, d: P) -> None:
        # Constructor body.
        v = h.pp  # tpyc: ok
        v.n += 1
        v = d
        self.seen = h.p.n


def nested(h: H, d: P) -> None:
    # A nested def binding its own parameter's property.
    def inner(k: H) -> None:
        v = k.pp  # tpyc: ok
        v.n += 2
        v = d
    inner(h)
    print("nested", h.p.n)


def closure(h: H, d: P) -> None:
    # A closure binding a captured holder's property.
    def inner() -> None:
        v = h.pp  # tpyc: ok
        v.n += 3
        v = d
    inner()
    print("closure", h.p.n)


def try_finally(h: H, d: P) -> None:
    # A try body with a finally.
    try:
        v = h.pp  # tpyc: ok
        v.n += 4
        v = d
    finally:
        print("try_finally", h.p.n)


def match_arm(h: H, d: P, k: int32) -> None:
    # A match arm.
    match k:
        case 1:
            v = h.pp  # tpyc: ok
            v.n += 5
            v = d
        case _:
            pass
    print("match_arm", h.p.n)


class Guard:
    def __enter__(self) -> Guard:
        return self

    def __exit__(self, et, ev, tb) -> None:
        pass


def with_body(h: H, d: P) -> None:
    # A with body.
    with Guard():
        v = h.pp  # tpyc: ok
        v.n += 6
        v = d
    print("with_body", h.p.n)


@error_return(Bad)
def er_body(h: H, d: P, fail: bool) -> int32:
    # An @error_return body.
    v = h.pp  # tpyc: ok
    v.n += 7
    v = d
    if fail:
        raise Bad
    return h.p.n


def main() -> None:
    d = P(0)
    print("ctor", Ctor(H(), d).seen)
    nested(H(), d)
    closure(H(), d)
    try_finally(H(), d)
    match_arm(H(), d, 1)
    with_body(H(), d)
    try:
        r = er_body(H(), d, False)
    except ReturnException:
        print("er_body failed")
    else:
        print("er_body", r)
