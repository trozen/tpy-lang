from da import f  # tpyc: ok


def get() -> str:
    return f(1) + " " + f("a")
