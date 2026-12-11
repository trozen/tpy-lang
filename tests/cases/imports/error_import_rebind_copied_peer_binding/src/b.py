from seed import C
# CPython copies seed's C here; TPy reads a's later class, another declaration
# than the `from seed import C` above bound (BUGS.md#cycle-from-import-reads-final-binding).
from a import C  # tpyc: warning(/CPython copies the 'C' that 'a' holds here \('seed\.C'\)/) error(/'from a import C' \(line 4\) rebinds 'C', which line 1 binds to an import of 'seed\.C'/)


def get() -> int:
    return C().v()
