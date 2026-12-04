# An imported `_` names what it binds, here a function (the gettext idiom),
# which is no type: the annotation's `_` is refused by its own spelling.
# (BUGS.md#gettext-underscore-import-no-holes)
from dep import tr as _


def main() -> None:
    xs: list[_] = [1, 2]  # tpyc: error(/Unknown type: _/)
    print(_("hi"), xs)


main()
