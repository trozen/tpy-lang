# Two star imports sharing a name are refused at the second
# (BUGS.md#import-rebinds-module-name-refused).
from a import *
from b import *  # tpyc: error(/'from b import \*' \(line 4\) rebinds 'f', which line 3 binds to an import of 'a\.f'/)


def main() -> None:
    print(f())


main()
