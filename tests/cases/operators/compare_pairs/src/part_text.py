# Every comparison operator over pairs of the str and bytes families.
from tpy import BytesView, String, StrView, char


def str_str(a: str, b: str) -> None:
    print("str_str", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def str_string(a: str, b: String) -> None:
    print("str_string", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def str_strview(a: str, b: StrView) -> None:
    print("str_strview", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def string_str(a: String, b: str) -> None:
    print("string_str", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def strview_str(a: StrView, b: str) -> None:
    print("strview_str", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def char_char(a: char, b: char) -> None:
    print("char_char", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def bytes_bytes(a: bytes, b: bytes) -> None:
    print("bytes_bytes", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def bytes_bytearray(a: bytes, b: bytearray) -> None:
    print("bytes_bytearray", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def bytearray_bytes(a: bytearray, b: bytes) -> None:
    print("bytearray_bytes", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def bytesview_bytes(a: BytesView, b: bytes) -> None:
    print("bytesview_bytes", a == b, a != b, a < b,
          a <= b, a > b, a >= b)


def main() -> None:
    str_str("ab", "ab")
    str_str("b", "b")
    str_string("ab", String("b"))
    str_string("b", String("a"))
    str_strview("ab", "b")
    str_strview("b", "ab")
    string_str(String("b"), "ab")
    string_str(String("a"), "b")
    strview_str("b", "ab")
    strview_str("ab", "b")
    s = "ab"
    char_char(s[0], s[1])
    bytes_bytes(b"ab", b"ab")
    bytes_bytes(b"b", b"b")
    bytes_bytearray(b"ab", bytearray(b"b"))
    bytes_bytearray(b"b", bytearray(b"ab"))
    bytearray_bytes(bytearray(b"b"), b"ab")
    bytearray_bytes(bytearray(b"ab"), b"b")
    bytesview_bytes(b"b", b"ab")
    bytesview_bytes(b"ab", b"b")
