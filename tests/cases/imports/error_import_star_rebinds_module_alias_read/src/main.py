# A star import copying a module over the module the name is bound to is
# refused, also where an annotation reads a type through the name
# (BUGS.md#import-rebinds-module-name-refused).
import r as q
from a import *  # tpyc: error(/'from a import \*' \(line 5\) rebinds 'q', which line 4 binds to module 'r'/)


def read(x: q.Tree) -> int:
    if isinstance(x, list):
        return q.v()
    return 0


def main() -> None:
    t: q.Tree = [3]
    print(read(t))


main()
