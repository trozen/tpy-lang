# A read of a package's name that could run before its submodule of that name
# is loaded: CPython then finds the other object. Refused even though this
# program calls `show` only after
# (LANGUAGE_FEATURES.md "Submodule namespace binding").
import pkg


def show() -> None:
    print(pkg.sub.who())  # tpyc: error(/CPython may find module 'spare' here; TPy reads 'sub' as module 'pkg.sub'/)


import pkg.sub

show()
