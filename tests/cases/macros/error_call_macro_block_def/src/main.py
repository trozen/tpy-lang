# A block holds no `def`; a macro's helper function is `ctx.emit_function`.
from bm import local_def


def main() -> None:
    local_def()  # tpyc: error(/call macro 'local_def' expands to a 'def', which a block cannot hold; emit it with ctx.emit_function/)


main()
