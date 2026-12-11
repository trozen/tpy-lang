from seed import X
from a import *  # tpyc: error(/'from a import \*' \(line 2\) rebinds 'X', which line 1 binds to an import of 'seed\.X'/)


def result() -> int:
    return X
