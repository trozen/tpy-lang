# A star import copying a module bound by `import q` over a class of that
# name is refused (BUGS.md#import-rebinds-module-name-refused).
class q:
    @staticmethod
    def v() -> int:
        return 1


from bridge import *  # tpyc: error(/'from bridge import \*' \(line 9\) rebinds 'q', which line 3 binds to its definition/)


def main() -> None:
    print(q.v())


main()
