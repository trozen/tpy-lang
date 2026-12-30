# A callback of another Optional width is refused without the lambda hint: the lambda
# would be refused too (BUGS.md#lambda-readonly-callback-optional-element-reject).
from typing import Callable
from tpy import int64


def text(v: int | None) -> str:
    return "none" if v is None else str(v)


def apply(g: Callable[[int64 | None], str], p: int64 | None) -> None:
    print(g(p))


def main() -> None:
    apply(text, 3)  # tpyc: error(/its parameter 'v' is int \| None and would receive int64 \| None$/)


main()
