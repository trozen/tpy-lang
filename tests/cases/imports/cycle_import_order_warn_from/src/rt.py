class B:
    def __init__(self, k: int) -> None:
        self.k = k


# Only declared: `from rt import *` binds it under TPy, never under CPython.
z: int
# Code the module runs binds other names, never `z`.
_ready = len("ready")
# Bound only in an arm sema decides dead, and by a walrus in a skipped
# operand: at import time both stay only declared, as CPython runs them.
dead_arm: int
if False:
    dead_arm = 1
skipped_walrus: int
_skipped = False and (skipped_walrus := 1)
