# One statement binding a name to two submodules is refused at its second
# clause (BUGS.md#import-rebinds-module-name-refused).
from q import a as m
from q import a as m, b as m  # tpyc: error(/'from q import a as m, b as m' \(line 4\) rebinds 'm', which line 4 binds to module 'q\.a'/)


def main() -> None:
    print(m.f())


main()
