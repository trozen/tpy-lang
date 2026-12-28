# Float divmod(): the quotient belongs to the remainder, also where a / b
# rounds up to the next integer; zero signs and infinities follow CPython.
def show(label: str, a: float, b: float) -> None:
    q, r = divmod(a, b)  # tpyc: ok
    print(label, q, r)


def main() -> None:
    # a / b rounds up to an integer the exact quotient is below.
    show("below ten", 1.0, 0.1)
    show("inexact divisor", 100.0, 0.3)
    show("large quotient", 1e17, 3.0)

    # (a - r) / b lands just below the integer it stands for.
    show("rounded up", 33.0, 0.1)

    # The remainder takes the divisor's sign and the quotient floors.
    show("negative divisor", 7.0, -3.0)
    show("negative dividend", -7.0, 3.0)
    show("both negative", -7.0, -3.0)

    # A zero remainder takes the divisor's sign, a zero quotient a / b's.
    show("exact, negative divisor", 6.0, -3.0)
    show("zero", 0.0, 3.0)
    show("negative zero", -0.0, 3.0)
    show("zero, negative divisor", 0.0, -3.0)
    show("small dividend", 1.0, 3.0)

    # An infinite divisor leaves the dividend, or steps past it.
    inf = float("inf")
    show("infinite divisor", 5.0, inf)
    show("infinite divisor, signs differ", -5.0, inf)

    # No finite answer: both parts are nan.
    show("infinite dividend", inf, 3.0)
    show("nan divisor", 3.0, float("nan"))

    try:
        show("by zero", 1.0, 0.0)
    except ZeroDivisionError:
        print("by zero ZeroDivisionError")


main()
