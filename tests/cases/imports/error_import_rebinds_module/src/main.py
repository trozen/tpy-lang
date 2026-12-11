# Binding a module name to another module is refused
# (BUGS.md#import-rebinds-module-name-refused).
import a as m
import b as m  # tpyc: error(/'import b as m' \(line 4\) rebinds 'm', which line 3 binds to module 'a'/)


def main() -> None:
    print(m.f())


main()
