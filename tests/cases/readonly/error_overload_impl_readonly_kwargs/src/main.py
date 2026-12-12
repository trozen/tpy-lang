# A `@readonly` @overload implementation's `**kwargs` pack under a plain
# stub is refused at that stub, as a named parameter is, though the body
# only reads the pack.
# Refuses valid Python: BUGS.md#overload-impl-readonly-unchecked.
from typing import TypedDict, Unpack, overload
from tpy import readonly, int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


class Args(TypedDict):
    p: P


@overload
def change(k: int32, **kw: Unpack[Args]) -> int32: ...  # tpyc: error(/stub parameter '\*\*kw' is not readonly, but the implementation declares it readonly/)
@overload
@readonly
def change(k: str, **kw: Unpack[Args]) -> int32: ...
@readonly
def change(k: int32 | str, **kw: Unpack[Args]) -> int32:
    return kw["p"].n


def main() -> None:
    p = P(5)
    print(change(0, p=p), p.n)


main()
