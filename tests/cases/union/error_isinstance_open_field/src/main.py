# isinstance() on a generic class's field whose type is a union with the
# class's open type parameter is refused, as on a parameter
# (BUGS.md#isinstance-typeparam-union-member-folds).
from tpy import Own, int64


class Holder[T]:
    def __init__(self, v: Own[T | int64]) -> None:
        self.v = v

    def is_str(self) -> bool:
        return isinstance(self.v, str)  # tpyc: error(/isinstance\(\) on 'T \| int64' is not supported yet/)


print(Holder[str]("a").is_str())
