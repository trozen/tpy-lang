# A sibling module's own overload set and repeated import: checked the
# same way as the entry module.
from typing import overload
from math import floor
from math import floor  # tpyc: ok


@overload
def size(x: int) -> int: ...
@overload
def size(x: str) -> int: ...
def size(x: int | str) -> int:  # tpyc: ok
    if isinstance(x, str):
        return len(x)
    return x


def main() -> None:
    print("sibling", size(3), size("abcd"), floor(2.5))
