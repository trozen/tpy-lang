import q as C
# The first item attaches the submodule `C`; the second item rebinds it.
import pkg.C as ignored, other as C  # tpyc: error(/'import pkg\.C as ignored, other as C' \(line 3\) rebinds 'C', which line 3 binds to its submodule 'pkg\.C'/)


def get() -> int:
    return C.v()
