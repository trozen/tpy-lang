# A resolver that raises is a located error naming it.
from em import q_raise


def main() -> None:
    print(q_raise(1))  # tpyc: error(/resolver macro 'em.q_raise' failed: no candidate/)


main()
