# A later import over a native_global is refused like one over any other
# module variable (BUGS.md#import-rebinds-module-name-refused).
from tpy import int32
from tpy.extern import native_global

X: int32 = native_global("tpy_x", binding="C")
from m import X  # tpyc: error(/rebinds 'X'/)


def main() -> None:
    print(X)


main()
