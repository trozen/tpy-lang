# A method that writes nothing but is not declared readonly.
from tpy import int32


class Gauge:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def get(self) -> int32:
        return self.n
