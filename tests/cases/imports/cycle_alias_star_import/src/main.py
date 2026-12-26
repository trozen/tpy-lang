# An import-cycle member's alias names a class it star-imports from outside
# the cycle, through a star of a star.
import bridge
from tpy import int32


def value(c: bridge.Public) -> int32:
    return c.v()


def main() -> None:
    c = bridge.C()
    print(value(c), c.n)


main()
