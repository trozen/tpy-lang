# A named import through a relay before a star import of the same relay is
# refused (BUGS.md#alias-reexport-not-found); the star first is
# error_alias_reexport_named_beside_star. The star drops the earlier named
# import (BUGS.md#star-drops-earlier-named-import), so the refusal comes at
# the use, not at the import.
from relay import Shape as S
from relay import *


def f(x: S) -> int:
    return 1


print(f("a"))  # tpyc: error(/Type mismatch in argument 'x'/)
