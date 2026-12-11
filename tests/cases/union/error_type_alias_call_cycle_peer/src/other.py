from tpy import int32
from peer import Num


def run() -> int32:
    # The call of an import-cycle peer's alias.
    return Num(4)  # tpyc: error(/Type alias 'Num' is not callable/)
