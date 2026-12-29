# What a constant text may hold: quotes, a zero byte, characters outside ASCII, nothing.
from tpy import *


def given(s: str) -> int32:
    return len(s)


def constants():
    print("a \"quoted\" one, a 'quoted' one, a \\ and a ?? / {} {{ }}")
    print("a\ttab")
    print("two\nlines")
    print("written " "in " "parts")
    print("""over
two lines""")
    # A digit after a character that is written as a number is no part of it.
    print("\x07" "1" == "\x071")
    print("\x7f" + "9" == "\x7f9")
    # C++ takes the first zero byte for the end where nobody says how long a text is.
    zero = "a\0b"
    print(len(zero))
    print(len("a\0b"))
    print(given("a\0b"))
    print(zero == "a\0b")
    print(zero == "a")
    print(zero < "a\0c")
    zero += "c\0"
    print(len(zero))
    # Two question marks and one more character are another one to an old C++ compiler.
    print("??/ ??' ??( ???")
    print(len(""))
    print("" < "\0")
    print("\u00e9t\u00e9 \u4f60\u597d \U0001f600")
    print("caf\u00e9" == "caf\u00e9")
