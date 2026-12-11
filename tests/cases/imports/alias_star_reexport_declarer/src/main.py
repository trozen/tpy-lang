# A star import of an alias its source only re-exports binds the
# declaration the source's binding records (`tpy`'s float64 under the
# name Conv), not another module's export of the same name (decoy.Conv).
import decoy
from relay import *


def ident(x: Conv) -> Conv:  # tpyc: ok
    return x


def main() -> None:
    print("declarer", ident(1.25), decoy.Conv(1.0))


main()
