# A later import over an imported native_global is refused like one over any
# imported variable (BUGS.md#import-rebinds-module-name-refused).
from a import x
from m import x  # tpyc: error(/rebinds 'x'/) -- replaces a's native_global x with m's x


def main() -> None:
    print(x)


main()
