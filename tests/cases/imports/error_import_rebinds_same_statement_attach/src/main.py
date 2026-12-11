# One statement's item rebinding the submodule another of its items attached
# is refused (BUGS.md#import-rebinds-module-name-refused).
import pkg


def main() -> None:
    print(pkg.get())


main()
