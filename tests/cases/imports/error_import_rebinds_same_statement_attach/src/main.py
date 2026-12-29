# One statement's item rebinding an earlier import, with the submodule another
# of its items attached between them, is refused (BUGS.md#import-rebinds-module-name-refused).
import pkg


def main() -> None:
    print(pkg.get())


main()
