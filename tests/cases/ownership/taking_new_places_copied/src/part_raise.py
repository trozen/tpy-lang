# `raise e` of an exception something else still reaches: the handler gets an
# object of its own.
from tpy import int32

from fixtures import E


class Holder:
    e: E

    def __init__(self) -> None:
        self.e = E(1)


def used() -> None:
    e = E(1)
    try:
        raise e  # tpyc: warning(/copies E into owned storage/)
    except E as c:
        c.n = 9
    # CPython: 9
    print("used", e.n)


def in_loop() -> None:
    e = E(1)
    for i in range(2):
        try:
            raise e  # tpyc: warning(/copies E into owned storage/)
        except E as c:
            c.n += 1
    # CPython: 3
    print("loop", e.n)


def in_finally() -> None:
    e = E(1)
    try:
        raise e  # tpyc: warning(/copies E into owned storage/)
    except E as c:
        c.n = 9
    finally:
        # CPython: 9
        print("finally", e.n)


def nested() -> None:
    try:
        raise E(5)
    except E as e:
        try:
            raise e  # tpyc: warning(/copies E into owned storage/)
        except E as g:
            g.n = 9
        # CPython: 9
        print("nested", e.n)


def parameter(e: E) -> None:
    raise e  # tpyc: warning(/copies E into owned storage/)


def field(h: Holder) -> None:
    raise h.e  # tpyc: warning(/copies E into owned storage/)


def closure() -> None:
    e = E(1)

    def fail() -> None:
        raise e  # tpyc: warning(/copies E into owned storage/)

    try:
        fail()
    except E as c:
        c.n = 9
    # CPython: 9
    print("closure", e.n)


def borrowed_by_call() -> None:
    e = E(1)
    log = e.log()
    try:
        raise e  # tpyc: warning(/copies E into owned storage/)
    except E as c:
        c.xs.append(9)
    # CPython: 1
    print("borrowed by call", len(log))


def borrowed_by_field() -> None:
    e = E(1)
    xs = e.xs
    try:
        raise e  # tpyc: warning(/copies E into owned storage/)
    except E as c:
        c.xs.append(9)
    # CPython: 1
    print("borrowed by field", len(xs))


def callers() -> None:
    e = E(1)
    try:
        parameter(e)
    except E as c:
        c.n = 9
    h = Holder()
    try:
        field(h)
    except E as c:
        c.n = 9
    # CPython: 9 9
    print("callers", e.n, h.e.n)


def main() -> None:
    used()
    in_loop()
    in_finally()
    nested()
    closure()
    borrowed_by_call()
    borrowed_by_field()
    callers()
