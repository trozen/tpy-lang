# A try's arms join into one local of one type: a later `str` binding of the
# joined `float` is refused (LANGUAGE_FEATURES "Exception paths and definite assignment").


def risky(c: bool) -> None:
    if c:
        raise ValueError("e")


def f(c: bool) -> None:
    try:
        risky(c)
    except ValueError:
        x: float = 2.5
    else:
        x = 1
    x = "oops"  # tpyc: error(/Type mismatch/)
    print(x)


f(True)
