# A generic recursive alias a star import takes from a module that only
# re-exports it is bound to a refusal (BUGS.md#alias-reexport-not-found),
# so the builtin it shadows (`list`) never shows through.
from relay import *


def check(x: list[str]) -> bool:  # tpyc: error(/'list' is not supported through a star re-export yet/)
    return isinstance(x, list)


print(check(["a"]))
