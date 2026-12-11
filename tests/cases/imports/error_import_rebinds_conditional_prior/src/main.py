# An import over a name a compound statement may have bound is refused, also
# where the branch did not run (BUGS.md#import-rebind-conditional-binding-refused).
def enabled() -> bool:
    return False


if enabled():
    X: int = 2
from source import X  # tpyc: error(/'from source import X' \(line 9\) rebinds 'X', which line 7 binds to its assignment/)


def main() -> None:
    print(X)


main()
