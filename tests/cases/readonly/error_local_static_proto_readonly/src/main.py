# A static (non-@dynamic) protocol stays refused as a local type under
# `readonly[...]` too. (LANGUAGE_FEATURES "Readonly locals")
from typing import Protocol

from tpy import int32, readonly


class HasN(Protocol):
    def get(self) -> int32: ...


class C:
    def __init__(self, n: int32) -> None:
        self.n = n

    def get(self) -> int32:
        return self.n


def main() -> None:
    c = C(1)
    d: readonly[HasN] = c  # tpyc: error(/Protocol type 'HasN' cannot be used as a variable type/)
    print(d.get())


main()
