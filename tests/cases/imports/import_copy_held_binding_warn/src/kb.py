# One section per kind of later declaration (BUGS.md#cycle-from-import-reads-final-binding).
from __future__ import annotations

# A later `def`.
from ka import f  # tpyc: warning(/CPython copies the 'f' that 'ka' holds here \('seed\.f'\).*TPy reads 'ka''s later function 'f' \(ka\.py:7\)/)
# A later `type` alias, read under an `as` name.
from ka import T as Num  # tpyc: warning(/CPython copies the 'T' that 'ka' holds here \('seed\.T'\).*TPy reads 'ka''s later type alias 'T' \(ka\.py:11\)/)
# The same declaration before and after the suspension.
from ka import S  # tpyc: ok


def get() -> str:
    n: Num = 2
    return f"{f()} {n} {S().v()}"
