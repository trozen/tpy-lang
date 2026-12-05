# A handler's `as e` deletes `e` as the handler ends, though `e` was bound before
# the try (docs/LANGUAGE_FEATURES.md "Exception paths and definite assignment").


def risky(c: bool) -> None:
    if c:
        raise ValueError("boom")


def f(c: bool) -> None:
    e = "before"
    try:
        risky(c)
    except ValueError as e:
        pass
    print(e)  # tpyc: error(/variable 'e' may not be assigned at this point/)


f(False)
