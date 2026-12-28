# `ast.block` takes statements: an expression is made one by `ast.expr_stmt`.
from bm import run


def main() -> None:
    run(print(1))  # tpyc: error(/ast.block takes a list of statements$/)


main()
