# A generated name read where the expansion never binds it is refused.
from bm import unbound_fresh


def main() -> None:
    print(unbound_fresh())  # tpyc: error(/call macro 'unbound_fresh' reads the fresh binder 'x' where the expansion never binds it/)


main()
