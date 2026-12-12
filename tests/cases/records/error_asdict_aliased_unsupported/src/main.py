# An aliased import of dataclasses.asdict is refused as the plain one is
# (TODO.md "dataclass conversion", BUGS.md#asdict-astuple-unsupported).
from dataclasses import asdict as to_dict, dataclass

from tpy import int32


@dataclass
class P:
    x: int32
    y: int32


def main() -> None:
    p = P(1, 2)
    print(to_dict(p))  # tpyc: error(/asdict\(\) is not supported yet/)


main()
