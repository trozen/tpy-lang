# A dunder other than `__init__` / `__call__` refuses a per-call default
# (LANGUAGE_FEATURES "Default parameter and field values").
from tpy import ValueType, int64


class Tag(ValueType):
    v: int64

    def __init__(self, v: int64) -> None:
        self.v = v


class K:
    def __init__(self) -> None:
        pass

    def __str__(self, n: Tag = Tag(3)) -> str:  # tpyc: error(/default computed at each call \('Tag\(3\)'\), which is not allowed on special method '__str__'/)
        return f"K{n.v}"


def main() -> None:
    print(K())


main()
