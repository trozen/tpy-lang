# ctx.caller_ref names the caller module's own bindings: a name only the
# macro module's macro_deps names (here `bdep`) is no binding of the caller
# and is refused (docs/MACRO_DESIGN.md "Names").
from cm import peek


def main() -> None:
    print(peek())  # tpyc: error(/call macro 'peek' names 'bdep' through ctx.caller_ref\(\), which the calling module does not bind/)


main()
