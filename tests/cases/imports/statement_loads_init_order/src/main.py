# Each import statement initializes what it loads, in CPython's order,
# where it runs. A later import rebinding a name is refused
# (tests/cases/imports/error_import_rebinds_relative_from_list).
import pkg
print("plain: x")
from pkg import h  # tpyc: ok -- plain: pkg.h after the print before it
import mpkg.mac  # tpyc: ok -- macro: the macro-only submodule's package initializes
import p.aux_user


def main() -> None:
    print("plain:", h.N)
    p.aux_user.main()


main()
