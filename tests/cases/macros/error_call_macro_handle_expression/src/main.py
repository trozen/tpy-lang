# A generated name where an expression belongs is refused: ast.name() reads
# it.
from bm import handle_expr


def main() -> None:
    print(handle_expr())  # tpyc: error(/call macro 'handle_expr' puts a generated name where an expression belongs; read it with ast.name\(\) or call it with ast.call\(\)/)


main()
