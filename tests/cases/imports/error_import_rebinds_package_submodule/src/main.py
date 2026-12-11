# A package's import rebinding the submodule CPython attached to it is
# refused (BUGS.md#import-rebinds-module-name-refused).
import pkg


def main() -> None:
    print(pkg.C.v())


main()
