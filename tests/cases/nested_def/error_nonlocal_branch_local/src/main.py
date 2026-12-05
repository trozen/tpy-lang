# A name bound only inside an earlier `if` arm is no variable where the
# nested def is written, so `nonlocal` of it is refused (CPython accepts it).


def f(c: bool) -> None:
    if c:
        y = 2
        print("in arm", y)

    def g() -> None:
        nonlocal y  # tpyc: error(/No binding for nonlocal 'y' found in enclosing scope/)
        y = 12
        print(y)
    g()


f(True)
