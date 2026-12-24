from tpy import Comparable, dispatch, int32


# char and bool are Comparable, so the characters of a str sort; iterating a
# string literal gives its characters and no terminator.
def largest(s: str) -> None:
    print("max", max(s), min(s))


@dispatch
def pick(x: str) -> int32:
    return 1


@dispatch
def pick[T: Comparable](x: T) -> bool:
    return False


def of_char(s: str) -> None:
    # A char is no str: it takes the bound, where CPython has a str
    # (BUGS.md#char-picks-comparable-over-str).
    r = pick(s[0])  # tpyc: type(bool)
    print("pick", pick(s))


def main() -> None:
    s = "hello"
    print("variable", sorted(s), sorted(s, reverse=True))
    print("literal", sorted("hello"), len(sorted("hello")))  # not 6
    print("literal reversed", sorted("hello", reverse=True))
    print("empty", len(sorted("")))
    largest(s)
    of_char(s)
    flags = [True, False, True]
    print("bool", sorted(flags), max(flags))
