# Each import statement initializes what it loads, in CPython's order,
# where it runs -- and binds names as CPython binds them.
import pkg
print("plain: x")
from pkg import h  # tpyc: ok -- plain: pkg.h after the print before it
import mpkg.mac  # tpyc: ok -- macro: the macro-only submodule's package initializes
import p.user
import p.aux_user


def main() -> None:
    print("plain:", h.N)
    p.user.main()
    p.aux_user.main()


main()
