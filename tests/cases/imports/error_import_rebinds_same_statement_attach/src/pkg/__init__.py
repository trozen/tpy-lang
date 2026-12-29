import q as C
# The first item attaches the submodule `C`; the second rebinds `C`.
import pkg.C as ignored, other as C  # tpyc: error(/'import pkg\.C as ignored, other as C' \(line 3\) rebinds 'C', which line 1 binds to module 'q'/)


def get() -> int:
    return C.v()
