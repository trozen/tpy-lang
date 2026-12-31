# `+=` on a str parameter: the parameter is a borrowed view, so the new text
# is the function's own and the caller's stays. The owned local is pinned by
# tests/cases/str/str_view_init_coerce.


def shout(s: str) -> str:
    s += "!"
    return s


def main() -> None:
    t = "a text of its own"
    print(shout("hi"), shout(t), t)


main()
