# A `match` capture rebinding an `except E as e` capture is refused as the
# assignment is (LANGUAGE_FEATURES.md "Error Handling", `except E as e`).

class E(Exception):
    def __init__(self, n: int) -> None:
        super().__init__("e")
        self.n = n


def f() -> None:
    try:
        raise E(1)
    except E as e:
        other = E(2)
        match other:
            case E() as e:  # tpyc: error(/Cannot reassign exception variable 'e'/)
                print(e.n)
        print("rebound", e.n)
        raise


def main() -> None:
    try:
        f()
    except E as x:
        print("outer", x.n)


main()
