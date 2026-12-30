# A non-frozen dataclass cannot extend a frozen one, reached through its module.
from dataclasses import dataclass
import defs
from tpy import int32


@dataclass
class Sub(defs.Rec):  # tpyc: error(/Cannot inherit non-frozen @dataclass 'Sub' from frozen @dataclass 'Rec'/)
    b: int32 = 2


def main() -> None:
    print(Sub())


main()
