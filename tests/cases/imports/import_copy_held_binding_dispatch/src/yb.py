# CPython copies the `@dispatch` set; TPy reads the later class
# (BUGS.md#cycle-from-import-reads-final-binding).
from ya import g  # tpyc: warning(/CPython copies the 'g' that 'ya' holds here .*TPy reads 'ya''s later class 'g'/)


def get() -> int:
    return 7
