# A bare `Final` takes its type from a value, and a parameter has none.
# Restriction: LANGUAGE_FEATURES.md "Final Constants", Restrictions (v1).
from typing import Final


def f(x: Final) -> None:  # tpyc: error(/a bare 'Final' takes its type from the value only on a module-level or class-body constant/)
    print(x)


f(1)
