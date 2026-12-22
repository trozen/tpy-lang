# The import-order warnings run after a body fails too, over the bindings
# reached at import: the skipped walrus in `rt` leaves `x` only declared, so
# the cycle import of `x` warns before the error below stops the compile.
import xa


def main() -> None:
    n: int = "not an int"  # tpyc: error(/Type mismatch in variable 'n'/)
    xa.main()
    print(n)


main()
