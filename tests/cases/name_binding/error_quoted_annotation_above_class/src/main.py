# A quoted annotation above the module's own class of a builtin's name is
# refused like an unquoted one: both read the name where they stand.
from tpy import int32


def show(t: "TimeoutError") -> None:  # tpyc: error(/'TimeoutError' is read here as 'builtins.TimeoutError', but the definition on line 10 binds it; for the module's own definition, move that line above/)
    print("shown")


class TimeoutError:
    def __init__(self, v: int32) -> None:
        self.v = v


def main() -> None:
    show(TimeoutError(1))


main()
