# Star import: the same through `*`.
from sa import *  # tpyc: warning(/CPython copies the 'C' that 'sa' holds here \('seed\.C'\), as 'sa' is still being imported -- .*; TPy reads 'sa''s later class 'C' \(sa\.py:6\)/)


def get() -> int:
    return C().v()
