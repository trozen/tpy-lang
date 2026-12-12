# A `print` call a macro builds where the caller's module defines `print`
# is refused: the lowering resolves `print` again by its spelling
# (BUGS.md#macro-built-print-under-caller-binding).
from hm import say


def print(x: str) -> None:
    pass


def main() -> None:
    say("x")  # tpyc: error(/builds builtin 'print' where the caller binds 'print'; a shadowed builtin call of this kind is not supported yet/)


main()
