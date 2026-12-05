# The try's own finally reads a name its handler's `as e` deletes on the way
# out (docs/LANGUAGE_FEATURES.md "Exception paths and definite assignment").


def risky(c: bool) -> None:
    if c:
        raise ValueError("boom")


def f(c: bool) -> None:
    e = "before"
    try:
        risky(c)
    except ValueError as e:
        pass
    finally:
        print(e)  # tpyc: error(/variable 'e' may not be assigned at this point/)


f(False)
