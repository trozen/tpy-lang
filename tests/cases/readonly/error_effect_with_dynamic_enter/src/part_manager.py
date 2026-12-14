from typing import Protocol
from tpy import dynamic

@dynamic
class Enter(Protocol):
    def __enter__(self) -> int: ...


class M(Enter):
    xs: list[int]

    def __init__(self) -> None:
        self.xs = [1, 2]

    def __enter__(self) -> int:
        return len(self.xs)

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        print("exit", len(self.xs))
