# A generated name another module's macro installed, reused here, is refused.
from bfa import seed
from bm import reuse


@reuse
def g() -> int:  # tpyc: error(/a macro reused a generated name \('x'\) made for another module/)
    return 1


print(seed(), g())
