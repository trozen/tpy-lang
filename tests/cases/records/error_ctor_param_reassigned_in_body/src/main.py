# A ctor rebinding its str parameter is refused: the entry copy cannot precede
# the member-init list (TODO.md "Constructor parameter rename").
class Named:
    name: str

    def __init__(self, name: str) -> None:  # tpyc: error(/ctor.param_reassign_copy/)
        self.name = name
        name = "other"
        print(name)


def main() -> None:
    print(Named("a").name)


main()
