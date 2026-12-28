# A block is what a macro returns, not a part of another expression.
from bm import add


def main() -> None:
    print(add(1))  # tpyc: error(/call macro 'add' puts an ast.block inside other syntax; a block is only what the macro returns/)


main()
