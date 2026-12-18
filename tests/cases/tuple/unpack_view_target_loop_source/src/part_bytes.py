# The bytes twins: a bytes unpack target views or owns exactly as a str one.
from tpy import Own


def mkb() -> Own[list[tuple[bytes, int]]]:
    out: list[tuple[bytes, int]] = []
    for i in range(3):
        out.append((str(i).encode() * 30, i))
    return out


def junk() -> int:
    j = [str(i) * 30 for i in range(5, 9)]
    return len(j)


def findb(c: bool) -> tuple[bytes, int] | None:
    if c:
        return (b"3" * 30, 3)
    return None


# a loop's temporary source: the target outlives it, so it owns its bytes
def tmp_out_b() -> None:
    k = b""
    for t in mkb():
        k, n = t  # tpyc: ok
    print("tmp_out_b", k, junk())


# ... as the scalar twin does
def tmp_out_b_s() -> None:
    k = b""
    for t in mkb():
        k = t[0]
    print("tmp_out_b_s", k, junk())


# a narrowed Optional tuple local: the targets view it, as `a2 = r2[0]` does
def opt_local_b(c: bool) -> None:
    r2 = findb(c)
    if r2 is not None:
        a, n = r2  # tpyc: ok
        a2 = r2[0]
        print("opt_local_b", a, a2, n)


def main() -> None:
    tmp_out_b()
    tmp_out_b_s()
    opt_local_b(True)
