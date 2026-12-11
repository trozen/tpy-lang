# A second from-import of a name from another module is refused
# (BUGS.md#import-rebinds-module-name-refused).
from a import f
from b import f  # tpyc: error(/'from b import f' \(line 4\) rebinds 'f', which line 3 binds to an import of 'a\.f'/)


def main() -> None:
    print(f())


main()
