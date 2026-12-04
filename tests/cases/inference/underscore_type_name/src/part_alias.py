# A `type _ = ...` alias names its target with `_`.
from __future__ import annotations

from tpy import int64

type _ = int64


def main() -> None:
    n: _ = 5000000000  # tpyc: ok type(int64)
    print("alias:", n + 1)
