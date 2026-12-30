# A value whose type is a protocol without text has none, whatever it holds:
# `str(x)` is refused where `print(x)` works (docs/LANGUAGE_FEATURES.md "One
# text for every type").
from typing import Sized
from tpy import readonly


def text(x: readonly[Sized]) -> str:
    return str(x)  # tpyc: error(/str\(\) cannot convert/)


def main() -> None:
    print(text([1]))


main()
