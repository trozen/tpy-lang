# The statements a slot is declared ahead of, each named in the warning's
# escape: a with, a loop (its body or its variable), a try, a match; a
# walrus's borrow tuple builds only its value elements ahead.
from tpy import int32
from fixtures import Noisy


class Ref:
    def __init__(self, x: int32 = 0) -> None:
        print("ref init", x)
        self.x = x


class Ctx:
    def __enter__(self) -> int32:
        return 1

    def __exit__(self, t: None, v: None, tb: None) -> None:
        pass


def in_with() -> None:
    # with: bound in the body, read after it.
    with Ctx():  # tpyc: warning(/created empty before the with/)
        z = Noisy(1)
    print("with", z.v)


def in_loop(n: int32) -> None:
    # loop: bound in the body, read after it.
    while True:  # tpyc: warning(/created empty before the loop/)
        z = Noisy(n)
        break
    print("loop", z.v)


def loop_var() -> None:
    # loop variable read after the loop.
    xs = [Noisy(7)]
    for item in xs:  # tpyc: warning(/created empty before the loop/)
        pass
    print("loop var", item.v)


def in_try() -> None:
    # try: bound in the body and in the handler.
    try:  # tpyc: warning(/created empty before the try/)
        z = Noisy(3)
    except ValueError:
        z = Noisy(4)
    print("try", z.v)


def in_match(k: int32) -> None:
    # match: bound in every case.
    match k:  # tpyc: warning(/created empty before the match/)
        case 1:
            z = Noisy(5)
        case _:
            z = Noisy(6)
    print("match", z.v)


def walrus_borrow_tuple(a: Ref) -> None:
    # The tuple holds a pointer to `a`: nothing is built ahead.
    print("walrus_borrow_tuple", (t := (1, a))[1].x)  # tpyc: ok


def main() -> None:
    walrus_borrow_tuple(Ref(3))
    in_with()
    in_loop(2)
    loop_var()
    in_try()
    in_match(1)
