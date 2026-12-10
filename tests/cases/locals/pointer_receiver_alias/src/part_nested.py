# A nested def gets the per-function facts its plain twin gets: a match
# capture inside it, and a move of its own local.
from __future__ import annotations
from tpy import int32


class R:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


def plain_capture() -> None:
    s0 = R(1)
    match s0:
        case v:
            v.x += 1
    print("nested plain capture", s0.x)


def nested_capture() -> None:
    def inner() -> None:
        s0 = R(1)
        match s0:
            case v:  # tpyc: ok
                v.x += 1
        print("nested inner capture", s0.x)
    inner()


def closure_capture() -> None:
    s0 = R(1)

    def inner() -> None:
        match s0:
            case v:  # tpyc: ok
                v.x += 1
    inner()
    print("nested closure capture", s0.x)


def nested_move() -> None:
    def inner() -> int32:
        cell = R(5)
        # The last use of `cell`: a move, as in the plain function.
        target = cell  # tpyc: ok
        target.x += 1
        return target.x
    print("nested move", inner())


def main() -> None:
    plain_capture()
    nested_capture()
    closure_capture()
    nested_move()
