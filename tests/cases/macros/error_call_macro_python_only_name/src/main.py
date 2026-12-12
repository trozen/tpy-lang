# A macro naming a Python-only definition of its own module (never
# compiled) through ctx.module() is refused: an expansion names only
# compiled code (docs/MACRO_DESIGN.md "Names").
from pym import count


def main() -> None:
    print(count([0, 1]))  # tpyc: error(/names 'len' of macro module 'pym', which is not one of its call macros; an expansion can name only compiled code/)


main()
