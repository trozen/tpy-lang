# Every argument runs before a computed sep=, and all of them before the text
# is written.
def tag(s: str) -> str:
    print("eval", s)
    return s


def main() -> None:
    d = "-"
    print(tag("a"), tag("b"), sep=d + "|")  # tpyc: ok


main()
