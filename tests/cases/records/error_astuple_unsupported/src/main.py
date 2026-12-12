# dataclasses.astuple is not supported yet (TODO.md "dataclass conversion",
# BUGS.md#asdict-astuple-unsupported): a located error at the call.
from dataclasses import astuple, dataclass

from tpy import int32


@dataclass
class P:
    x: int32
    y: int32


def main() -> None:
    p = P(1, 2)
    print(astuple(p))  # tpyc: error(/astuple\(\) is not supported yet/)


main()
