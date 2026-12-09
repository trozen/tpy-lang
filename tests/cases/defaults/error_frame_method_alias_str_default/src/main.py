# A generator method's same-module recursive-alias default: filled at the call,
# the frame would keep the statement's conversion temporary, so it is refused
# at the def (BUGS.md#frame-arg-conversion-temp-dangles).
from typing import Iterator
from tpy import readonly

type L = str | list[L]


def show(x: readonly[L]) -> str:
    if isinstance(x, str):
        return x
    return "list"


class D:
    def __init__(self) -> None:
        pass

    # The str literal default at the alias parameter of a generator method.
    def gen(self, x: readonly[L] = "abcdefghijklmnopqrstuvwxyz0123456789") -> Iterator[str]:  # tpyc: error(/not yet supported by C\+\+ code generation/)
        yield show(x)


def main() -> None:
    for s in D().gen():
        print(s)


main()
