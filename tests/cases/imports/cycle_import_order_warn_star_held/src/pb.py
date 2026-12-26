# A star above holds E alone. TPy reads both names of the later star; under
# CPython E is the earlier star's and F is never bound in `pb`.
from one import *
from pa import *  # tpyc: warning(/'pa' is still being imported -- .* before it defines 'E', 'F'; CPython's star import binds none of them here, so a use of them raises NameError or reads the binding it had before that import\. Define them above that import in pa\.py, or import 'pb' before 'pa' in main\.py\./)


def main() -> None:
    print("mixed, held by a star:", E().v, F().w)
