# `ctx.bind` sets a variable before the statements of the macro's block, so a
# macro that returns an expression cannot use it.
from bm import double


def main() -> None:
    print(double(3))  # tpyc: error(/call macro 'double' binds an argument \(ctx.bind\), which needs statements: return ast.block/)


main()
