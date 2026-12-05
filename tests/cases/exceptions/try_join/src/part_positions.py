# The try join at other positions: method, constructor, @error_return body,
# nested try, loop, match arm, a try no path leaves, an unreachable try.
from typing import Iterator

from tpy import error_return, ReturnException


def risky(c: bool) -> None:
    if c:
        raise ValueError("e")


class Counter:
    total: int

    def __init__(self) -> None:
        self.total = 0

    def add(self, c: bool) -> None:
        # method: the handler and the else bind the name first.
        try:
            risky(c)
        except ValueError:
            step = 1
        else:
            step = 10
        self.total += step  # tpyc: ok


class Level:
    n: int

    def __init__(self, c: bool) -> None:
        # constructor: the handler and the else bind the local first.
        try:
            risky(c)
        except ValueError:
            lv = 1
        else:
            lv = 2
        self.n = lv  # tpyc: ok


class Fail(Exception, ReturnException):
    pass


@error_return(Fail)
def er_join(c: bool) -> int:
    # @error_return body: a throw-tier try joins a local.
    try:
        risky(c)
    except ValueError:
        k = 1
    else:
        k = 2
    return k  # tpyc: ok


def call_er(c: bool) -> int:
    try:
        return er_join(c)
    except Fail:
        return -1


def handler_loop_else(c: bool) -> None:
    # The body binds the name, a handler binds it only in a loop: the else
    # still reads the body's binding.
    try:
        risky(c)
        x = 33
    except ValueError:
        for i in [8, 9]:
            x = i
    else:
        print("handler_loop_else", x)  # tpyc: ok


def gen(xs: list[int]) -> Iterator[int]:
    for x in xs:
        yield x


def kept_generator(c: bool) -> int:
    # Every arm leaves: a generator over a local stays in the try body, as
    # in the `if` twin.
    local = [1, 2]
    try:
        risky(c)
        g = gen(local)  # tpyc: ok
        for v in g:
            print("kept_generator", v)
        return 0
    except ValueError:
        return 1


def unreachable_try(c: bool) -> int:
    # A try after a `return` is unreachable: its handler does not revive the
    # arm, so only the `else` arm's binding reaches the read.
    if c:
        return 42
        try:
            risky(c)
        except ValueError:
            pass
    else:
        x = 7
    return x  # tpyc: ok


def nested(c1: bool, c2: bool) -> None:
    # nested try: the inner try's join feeds the outer try's normal arm.
    try:
        try:
            risky(c1)
        except ValueError:
            inner = 1
        else:
            inner = 2
        risky(c2)
        outer = inner * 10
    except ValueError:
        outer = -1
    print("nested", c1, c2, outer)


def retry() -> None:
    # A retry loop: the handler continues, the else binds and breaks.
    attempts = 0
    while True:
        attempts += 1
        try:
            risky(attempts < 3)
        except ValueError:
            continue
        else:
            got = attempts * 100
            break
    print("retry got", got)  # tpyc: ok


def loop_capture_finally(xs: list[int]) -> None:
    for i in xs:
        try:
            risky(i == 2)
            last = i
        except ValueError:
            print("loop_capture_finally skip", i)
            continue
        finally:
            print("loop_capture_finally fin", i)
        print("loop_capture_finally last", last)  # tpyc: ok


def in_match(k: int, c: bool) -> None:
    # match arm: the try's join is the arm's binding.
    match k:
        case 0:
            try:
                risky(c)
            except ValueError:
                v = "zero-err"
            else:
                v = "zero-ok"
        case _:
            v = "other"
    print("in_match", k, c, v)  # tpyc: ok


def numeric_join(c: bool) -> None:
    # One declaration, one type: the handler's float joins the else's int.
    try:
        risky(c)
    except ValueError:
        x: float = 2.5
    else:
        x = 2
    # Compared, not printed: the float slot prints the else's 2 as 2.0.
    print("numeric_join", x > 2.0)  # tpyc: ok


def keyword_name(c: bool) -> None:
    # A name spelled like a C++ keyword declared in front of the try is
    # declared under the spelling its reads use.
    try:
        risky(c)
        switch = 1
    except ValueError:
        switch = 2
    print("keyword_name", switch)  # tpyc: ok


def nested_def_join(c: bool) -> int:
    # nested def: a try in its body joins as in any function.
    def inner() -> int:
        try:
            risky(c)
            v = 1
        except ValueError:
            v = 2
        return v  # tpyc: ok
    return inner()


def main() -> None:
    cnt = Counter()
    cnt.add(True)
    cnt.add(False)
    print("method", cnt.total)
    print("constructor", Level(True).n, Level(False).n)
    print("er_join", call_er(True), call_er(False))
    handler_loop_else(True)
    handler_loop_else(False)
    k0 = kept_generator(False)
    k1 = kept_generator(True)
    print("kept_generator", k0, k1)
    print("unreachable_try", unreachable_try(False), unreachable_try(True))
    for c1 in [False, True]:
        for c2 in [False, True]:
            nested(c1, c2)
    retry()
    loop_capture_finally([1, 2, 3])
    in_match(0, True)
    in_match(0, False)
    in_match(1, False)
    numeric_join(True)
    numeric_join(False)
    print("nested_def_join", nested_def_join(True), nested_def_join(False))
    keyword_name(True)
    keyword_name(False)
