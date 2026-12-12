# dataclasses.asdict is not supported yet (TODO.md "dataclass conversion",
# BUGS.md#asdict-astuple-unsupported): a located error at the call.
import dataclasses
from dataclasses import dataclass

from tpy import int32


@dataclass
class P:
    x: int32
    y: int32


def main() -> None:
    p = P(1, 2)
    print(dataclasses.asdict(p))  # tpyc: error(/asdict\(\) is not supported yet/)


main()
