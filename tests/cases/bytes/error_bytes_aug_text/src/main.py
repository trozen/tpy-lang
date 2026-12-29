# `b += s` with a text on the right is the error of `b + s`, at its line.


def f(b: bytes, s: str) -> bytes:
    t = b + b"."
    t += s  # tpyc: error(/^Invalid operand types for '\+': bytes and str$/)
    return t


print(f(b"a", "x"))
