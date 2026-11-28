# The protocols the selection sections rank against.
from typing import Protocol
from tpy import int32, readonly


class Reader(Protocol):
    @readonly
    def read(self) -> int32: ...


class Tagged(Protocol):
    def tag(self) -> int32: ...
