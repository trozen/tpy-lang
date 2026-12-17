# A class whose `__call__` is a generator, imported by main.py.
from typing import Iterator
from tpy import int32


class RemoteTask:
    def __init__(self, v: int32) -> None:
        self.v = v

    def __call__(self) -> Iterator[int32]:
        yield self.v
