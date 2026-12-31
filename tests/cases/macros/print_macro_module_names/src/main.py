# A print of a module's own names beside a call that replaces them: each value is the one from when
# its argument was evaluated. One file, as every print here reads variables of its own module.

s = "sssssssssssssssssssssssssssssssssssssssss"
b = 1.5
o = True
by = b"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

# Long enough to have memory of their own, which the calls below replace.
T = "a long enough text so that the buffer is on the heap 0123456789"
B = b"module bytes that are long enough to be on the heap"


def ch(x: str) -> str:
    global s, b, o, by
    s = s + x
    b = b * 2
    o = not o
    by = by + b"!"
    return x


def main() -> None:
    global s
    # `ch` changes all four names; the ones after it are the new values.
    print(s, b, o, by, ch("1"), s, b, o, by, sep=s, end=ch("e\n"))
    print(o, ch("q"), o, end=s + "\n", sep=ch("w"))
    print(s, end=s)
    print(sep=s)
    print(s)
    print(s, sep=ch("r"))
    print(s, end=ch("r\n"))
    print("lit", s, ch("5"))


def st(s: str) -> str:
    global T
    T = s + s + s
    return T


def p(a: str) -> None:
    # `a` may be a view of the text that `st` replaces.
    print(a, st("another long text that takes heap storage"), a)


def q(a: str) -> str:
    st(a + "zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz")
    return a


def text_views() -> None:
    s = T
    print(s, st("yet another long text that takes heap storage"), s)
    p(T)
    print(T, sep=T, end=st("end end end end end end end end end\n"))
    print(q(T), T)
    print(T, q(T))


def sb(x: bytes) -> bytes:
    global B
    B = x + x
    return B


def idb(x: bytes) -> bytes:
    return x


def pb(b: bytes) -> None:
    # `b` may be a view of the bytes that `sb` replaces.
    print(b, sb(b"new long long long long long long long long long"), b)


def byte_views() -> None:
    print(B, sb(b"one long long long long long long long"), B)
    print("k", idb(B + b"tail"), idb(b"\x7f\x80\xffok"))
    pb(b"abc" + b"d")
    print(B == b"x", len(B), sep="'")
    pb(B)


print("[in a function]")
main()
print("[in the module's own code]")
print(s, b, o, by, ch("1"), s, b, o, by, sep=s, end=ch("e\n"))
print("[views of a text]")
text_views()
print("[views of bytes]")
byte_views()
