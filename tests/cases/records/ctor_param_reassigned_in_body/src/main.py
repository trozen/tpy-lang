# A constructor stores its str parameter in a field and then rebinds it: the
# field keeps the caller's text.
class Named:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name
        name = "other"  # tpyc: ok
        print(name)


def main() -> None:
    print(Named("a").name)


main()
