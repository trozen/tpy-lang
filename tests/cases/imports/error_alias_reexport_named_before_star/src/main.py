# A named import through a relay before a star import of the same relay is
# refused (BUGS.md#alias-reexport-not-found); the star first is
# error_alias_reexport_named_beside_star. The error stands on the module's last
# import statement (BUGS.md#user-module-import-error-last-line).
from relay import Shape as S
from relay import *  # tpyc: error(/'Shape' not found in module 'relay'/)


def f(x: S) -> int:
    return 1


print(f("a"))
