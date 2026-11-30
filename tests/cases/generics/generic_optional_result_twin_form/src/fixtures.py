# Shared fixtures: a reference class, a value record and the two generic
# readers every section prints through.
from tpy import int32, ValueType


class C:
    def __init__(self, n: int32) -> None:
        self.n = n


class V(ValueType):
    s: str

    def __init__(self, s: str) -> None:
        self.s = s


def opt[T](x: T) -> T | None:
    return x


def nothing[T](x: T) -> T | None:
    return None


def show[T](tag: str, o: T | None) -> None:
    if o is None:
        print(tag, "none")
    else:
        print(tag, "some", o)


def mod_take[T](x: T, o: T | None) -> bool:
    return o is None


class ModStat:
    @staticmethod
    def take[T](x: T, o: T | None) -> bool:
        return o is None
