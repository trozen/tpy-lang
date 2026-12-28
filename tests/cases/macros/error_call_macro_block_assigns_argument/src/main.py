# A block may not assign to what `ctx.bind` gave: whether the caller's
# variable changes would depend on what the caller wrote.
from bm import bump


def main() -> None:
    n = 1
    bump(n)  # tpyc: error(/call macro 'bump' assigns to an argument; copy it to a generated name first \(ast.fresh_tmp\)/)
    print(n)


main()
