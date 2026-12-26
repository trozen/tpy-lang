# A plain `Figure = Circle | Rect` over imported classes is no type yet: the
# error where it is used as one says to write the `type` statement
# (BUGS.md#plain-union-alias-imported-members-unknown).
from shapes import Circle, Rect

Figure = Circle | Rect


def describe(f: Figure) -> None:  # tpyc: error(/Unknown type: Figure; 'Figure = Circle \| Rect' over imported classes is not read as a type yet, write 'type Figure = Circle \| Rect'/)
    print("circle" if isinstance(f, Circle) else "rect")


def main() -> None:
    describe(Circle())
    describe(Rect())


main()
