# A `match` over a generic `T | None` subject is refused, its capture with it
# (BUGS.md#generic-optional-match-refused).
def is_none[T](o: T | None) -> bool:
    match o:  # tpyc: error(/stmt.match/)
        case None:
            return True
        case x:
            return False


def main() -> None:
    print(is_none(1))


main()
