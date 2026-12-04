# The enclosing `T` the annotation spells is `T`, not a second hole: a value
# disagreeing with it is refused as in `tuple[int32, T]`.
# (LANGUAGE_FEATURES "`_` wildcard type arguments")
def f[T](v: T) -> None:
    x: tuple[_, T] = (2, "wrong")  # tpyc: error(/expected T, got str/)
    print(x, v)


f(3)
