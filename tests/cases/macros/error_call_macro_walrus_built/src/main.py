# A call macro builds no `:=`: only a walrus the caller wrote (and the
# parser's order rule judged) may stand in an expansion; a macro binds with
# ast.fresh_tmp and an assignment in a helper (docs/MACRO_DESIGN.md "Names").
from bm import walrus_built


def main() -> None:
    print(walrus_built(3))  # tpyc: error(/call macro 'walrus_built' cannot build ':='; bind with ast.fresh_tmp and an assignment, or emit a helper/)


main()
