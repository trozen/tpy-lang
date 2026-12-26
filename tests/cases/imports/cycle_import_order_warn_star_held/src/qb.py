# A star above holds both names: under CPython each use reads its binding.
from other import *
from qa import *  # tpyc: warning(/'qa' is still being imported -- .* before it defines 'E', 'F'; CPython's star import binds none of them here, so a use of them reads the binding they had before that import\. Define them above that import in qa\.py, or import 'qb' before 'qa' in main\.py\./)


def main() -> None:
    print("all held by a star:", E().v, F().w)
