# A helper handle in a binding position is refused.
from bm import bind_helper


def main() -> None:
    print(bind_helper())  # tpyc: error(/call macro 'bind_helper' binds helper 'bh'/)


main()
