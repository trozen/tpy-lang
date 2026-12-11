# A module importing its own name before it declares it again
# (BUGS.md#cycle-from-import-reads-final-binding).
from seed import v
from selfq import v as was  # tpyc: warning(/CPython copies the 'v' that 'selfq' holds here \('seed\.v'\), as 'selfq' imports from itself while it runs; TPy reads 'selfq''s later function 'v'/)


def v() -> int:  # noqa: F811
    return 1


def get() -> int:
    return was()
