# ctx.builtin of a name no builtin has is refused.
from bm import no_builtin


def main() -> None:
    print(no_builtin())  # tpyc: error(/ctx.builtin\('no_such_builtin'\): no builtin 'no_such_builtin'/)


main()
