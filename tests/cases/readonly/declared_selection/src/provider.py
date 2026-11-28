# Providers imported by the selection sections: their read writes nothing,
# and only Sealed declares it readonly.
from tpy import int32, readonly


class Gauge:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def read(self) -> int32:
        return self.n

    def tag(self) -> int32:
        return self.n


class Dial:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    # Writes nothing, but not declared readonly.
    def read(self) -> int32:
        return self.n

    def tag(self) -> int32:
        return self.n


# No tag: under CPython's dispatch stand-in only the Reader variant binds.
class Sealed:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    @readonly
    def read(self) -> int32:
        return self.n
