# `except E as e` binds the caught exception as a mutable variable.
from typing import Iterator


class Fail(Exception):
    code: int

    def __init__(self, code: int) -> None:
        super().__init__("fail")
        self.code = code


def bump(e: Fail) -> None:
    e.code += 10


def field_assign() -> None:
    try:
        try:
            raise Fail(1)
        except Fail as e:
            # The handler writes the caught object, which a bare raise rethrows.
            e.code = 2  # tpyc: ok
            raise
    except Fail as outer:
        print("except field", outer.code)


def alias_and_pass() -> None:
    try:
        raise Fail(3)
    except Fail as exc:
        # An alias and a writing callee both reach the caught object.
        e2 = exc  # tpyc: ok
        e2.code += 1
        bump(exc)  # tpyc: ok
        print("except alias", exc.code)


def narrowed() -> None:
    try:
        raise KeyboardInterrupt()
    except BaseException as e:
        print("except isinstance", isinstance(e, KeyboardInterrupt))  # tpyc: ok


def gen() -> Iterator[int]:
    try:
        yield 1
        raise Fail(5)
    except Fail as e:
        # The resumable handler binds the same way.
        bump(e)  # tpyc: ok
        yield e.code


def main() -> None:
    field_assign()
    alias_and_pass()
    narrowed()
    for v in gen():
        print("except gen", v)
