# `ctx.bind` takes an argument of the call, not its syntax (`arg.expr`).
from bm import show


def main(n: int) -> None:
    show(n)  # tpyc: error(/macro 'show': ctx.bind takes an argument of the call$/)


main(1)
