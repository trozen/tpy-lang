# A named import rebinding a class the module declared is refused
# (BUGS.md#import-rebinds-module-name-refused).
from tpy import int32


class C:
    def __init__(self) -> None:
        pass

    def v(self) -> int32:
        return 1


from s import C  # tpyc: error(/'from s import C' \(line 14\) rebinds 'C', which line 6 binds to its definition/)

type Public = C | list[Public]


def main() -> None:
    print(C().v())


main()
