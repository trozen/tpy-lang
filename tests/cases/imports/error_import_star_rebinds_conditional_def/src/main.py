# A star import copying a name its source binds only in a compound statement
# is refused over an earlier binding: TPy's star expansion does not bind it
# (BUGS.md#import-rebinds-module-name-refused).
def f() -> int:
    return 2


from a import *  # tpyc: error(/'from a import \*' \(line 8\) rebinds 'f', which line 4 binds to its definition; TPy does not bind it there, where CPython does/)


def main() -> None:
    print(f())


main()
