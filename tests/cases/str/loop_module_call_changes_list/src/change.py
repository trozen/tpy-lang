from tpy.extern import cpp_template

TEXTS = ["the first text, too long for the small buffer", "the second text, as long as that one"]


def replace_first() -> None:
    TEXTS[0] = "another text that is too long for the small buffer"


@cpp_template("{0}.clear()")
def wipe(xs: list[str]) -> None: ...


@cpp_template("::tpyapp::change::replace_first()")
def fire() -> None: ...
