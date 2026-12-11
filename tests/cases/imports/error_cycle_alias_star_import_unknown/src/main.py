# An import-cycle member's alias naming a star-imported class is not
# resolved yet (BUGS.md#cycle-alias-star-import-unknown).
import bridge
from tpy import int32


def value(c: bridge.Public) -> int32:
    return c.v()


def main() -> None:
    print(value(bridge.C()))


main()
