# dataclasses.astuple through the module is not supported yet either
# (TODO.md "dataclass conversion", BUGS.md#asdict-astuple-unsupported).
import dataclasses
from dataclasses import dataclass

from tpy import int32


@dataclass
class P:
    x: int32
    y: int32


def main() -> None:
    p = P(1, 2)
    print(dataclasses.astuple(p))  # tpyc: error(/astuple\(\) is not supported yet/)


main()
