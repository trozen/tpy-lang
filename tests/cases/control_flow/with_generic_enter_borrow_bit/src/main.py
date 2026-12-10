# A generic context manager's `__enter__` lending a module global reads the
# same self-borrow verdict as its non-generic twin (sections in part_generic).
import part_generic


def main() -> None:
    part_generic.main()


main()
