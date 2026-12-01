# A raised exception is copied, so an exception class must be copyable
# (docs/EXCEPTION_DESIGN.md "Copy-Constructibility Constraint"): one
# defining __del__ is refused.


class Closing(Exception):  # tpyc: error(/Exception class 'Closing' cannot be copied: it defines __del__ and no __copy__ of its own; exceptions must be copyable/)
    def __del__(self) -> None:
        pass


def main() -> None:
    try:
        raise Closing("x")
    except Closing:
        print("caught")


main()
