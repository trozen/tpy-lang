# Keyword gap-filling past generic `None` defaults: f(1, c=3) skips
# `b: T | None = None`, which the body replaces by the type's default value.
from tpy import Default, int32, make_default


def show[T: Default](v: T | None) -> None:
    if v is None:
        d: T = make_default()
        print(d)
    else:
        print(v)


def three_params[T: Default](a: T, b: T | None = None, c: T | None = None) -> None:
    print(a)
    show(b)
    show(c)

def main() -> None:
    three_params[int32](10, c=5)
    three_params[int32](1, 2, 3)
    # T inferred from first arg
    three_params(42)

main()
