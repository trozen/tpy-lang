# What constant bytes may hold: quotes, zero, what is no character, nothing.
from tpy import *


def given(s: bytes) -> int32:
    return len(s)


def constants():
    print(b"a \"quoted\" one, a 'quoted' one, a \\ and a ?? / {} {{ }}")
    print(b"a\ttab")
    print(b"two\nlines")
    print(b"written " b"in " b"parts")
    print(b"""over
two lines""")
    # A digit after a byte that is written as a number is no part of it.
    print(b"\x07" b"1" == b"\x071")
    print(b"\x7f" + b"9" == b"\x7f9")
    # C++ takes the first zero byte for the end where nobody says how many bytes there are.
    zero = b"a\0b"
    print(len(zero))
    print(len(b"a\0b"))
    print(given(b"a\0b"))
    print(zero == b"a\0b")
    print(zero == b"a")
    print(zero < b"a\0c")
    zero += b"c\0"
    print(len(zero))
    # Two question marks and one more character are another one to an old C++ compiler.
    print(b"??/ ??' ??( ???")
    print(len(b""))
    print(b"" < b"\0")
    print(b"\x00\x01\x1f \x7f\x80\xfe\xff")
    print(b"caf\xc3\xa9" == b"caf\303\251")
    print(b"both ' and \"")
    print(b"only '")
