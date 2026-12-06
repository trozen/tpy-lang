# An `except E as e` capture refers to the caught exception object, as a loop
# variable refers to its element: rebinding it is refused like the loop
# variable's or parameter's rebind, since the write would land in the object
# a bare `raise` rethrows (CPython rebinds a local).

class E(Exception):
    def __init__(self, n: int) -> None:
        super().__init__("e")
        self.n = n

def f() -> None:
    try:
        raise E(1)
    except E as e:
        e = E(2)  # tpyc: error(/Cannot reassign exception variable 'e'/)
        print("rebound", e.n)
        raise

def main() -> None:
    try:
        f()
    except E as x:
        print("outer", x.n)

main()
