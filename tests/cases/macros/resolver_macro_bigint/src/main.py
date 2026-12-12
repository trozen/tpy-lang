# Under --default-int=BigInt a pending number reads as int at a resolver,
# and the committed call keeps it.
from rq import q_inc


def inc_int(x: int) -> int:
    return x + 1


def main() -> None:
    i = 0
    i = q_inc(i)  # tpyc: ok
    print("bigint default", i)


main()
