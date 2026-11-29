# The callees the sections share.
from tpy import StrView, char, int32


def grow(ys: list[int32]) -> bool:
    ys.append(7)
    return True


def tick(ys: list[int32]) -> int32:
    ys.append(9)
    return len(ys)


def grow_rows(rs: list[list[int32]]) -> int32:
    rs.append([7])
    return 5


def grow_maps(rs: list[dict[str, int32]]) -> int32:
    rs.append({"z": 1})
    return 5


def sink(label: str, n: int32) -> None:
    print("sink:", label, n)


def sink_int(a: int32, n: int32) -> None:
    print("sink_int:", a, n)


def sink_bytes(b: bytes, n: int32) -> None:
    print("sink_bytes:", b, n)


def sink_view(s: StrView, n: int32) -> None:
    print("sink_view:", s, n)


def sink_char(c: char, n: int32) -> None:
    print("sink_char:", c, n)
