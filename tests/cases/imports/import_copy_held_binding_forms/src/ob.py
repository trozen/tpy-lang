# CPython copies the first stub here (calling it raises), so it is not called.
from oa import g  # tpyc: warning(/CPython copies the 'g' that 'oa' holds here \('oa\.g', oa\.py:6\).*TPy reads 'oa''s later function 'g'/)


def get() -> int:
    return 1
