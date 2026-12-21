# The same import again after an assignment rebinds the name from that
# assignment: refused at that import, before the `def` after it.
# Rule: docs/LANGUAGE_FEATURES.md, Module-level names: one definition.
from math import ceil
ceil = 3
from math import ceil  # tpyc: error(/'from math import ceil' \(line 6\) rebinds 'ceil', which line 5 binds to its assignment/)


def ceil() -> int:
    return 1
