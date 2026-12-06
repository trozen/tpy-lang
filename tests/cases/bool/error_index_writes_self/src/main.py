# `__index__` is implicitly readonly, like `__bool__` and `__len__`: one that
# writes self is refused at its definition (`@readonly(False)` keeps it legal;
# LANGUAGE_FEATURES.md "Decorators", implicit readonly on dunders).
from tpy import int32


class Index:
    calls: int32

    def __init__(self) -> None:
        self.calls = 0

    def __index__(self) -> int32:
        self.calls += 1  # tpyc: error(/Cannot mutate readonly reference/)
        return 0


def main() -> None:
    print(bool(Index().__index__()))


main()
