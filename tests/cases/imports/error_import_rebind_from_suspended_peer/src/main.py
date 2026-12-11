# A named import rebinding a declared class from a cycle peer that has not
# bound the name yet is refused (BUGS.md#import-rebinds-module-name-refused).
import b


def main() -> None:
    print(b.C().v())


main()
