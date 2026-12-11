# Named import: CPython copies seed's C, TPy reads na's later class
# (BUGS.md#cycle-from-import-reads-final-binding).
from na import C  # tpyc: warning(/CPython copies the 'C' that 'na' holds here \('seed\.C'\), as 'na' is still being imported -- .*; TPy reads 'na''s later class 'C' \(na\.py:6\)/)


def get() -> int:
    return C().v()
