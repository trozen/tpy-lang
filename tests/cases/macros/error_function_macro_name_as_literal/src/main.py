# A generated name a macro reads off the tree and writes into a string
# literal is refused: a generated name is never text.
from bm import mint, tok_literal


@tok_literal
@mint
def f() -> None:  # tpyc: error(/a macro used the generated name of 'x' as text \(a string or a non-name field\)/)
    print(1)


f()
