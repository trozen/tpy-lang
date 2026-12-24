# bytes-in-bytes substring containment, over each haystack of the bytes family
from tpy import BytesView, int32


def view(v: BytesView, sub: bytes, i: int32) -> None:
    # a haystack declared BytesView: a literal, a parameter and a slice needle
    print("view", b"b" in v, b"b" not in v, b"x" in v, sub in v, v[0:2] in v)
    print("view call", v.__contains__(b"b"), v.__contains__(sub))
    # an int needle still tests for one byte
    print("view int", 98 in v, 98 not in v, i in v, v.__contains__(98))


def empty(v: BytesView, e: BytesView, b: bytes, n: bytes) -> None:
    # an empty needle is in every haystack, an empty one included
    print("empty view", b"" in v, b"" not in v, b"" in e, e in e, b"x" in e)
    print("empty bytes", b"" in b, b"" in n, n in n, b"" not in n, b"x" in n)
    a = bytearray(b"abc")
    z = bytearray(b"")
    print("empty bytearray", b"" in a, b"" in z, b"" not in z, b"x" in z)


def main() -> None:
    # never written, so `data` settles as a BytesView
    data = b"hello world"
    print(b"world" in data)   # True
    print(b"xyz" in data)     # False
    print(b"" in data)        # True (empty always matches)
    print(b"hello world" in data)  # True (exact match)
    # Single byte via int still works
    print(104 in data)  # True ('h' = 104)
    print(0 in data)    # False
    view(b"abc", b"bc", 97)
    empty(b"abc", b"", b"abc", b"")


main()
