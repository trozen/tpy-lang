# Moving the matched local out of its class arm. `Token` is @nocopy, so a
# copy in place of the move would not compile.
from tpy import Own, int32

from fixtures import A, Token, find, find_token


def return_local(k: int32) -> Own[A] | None:
    m = find(k)
    match m:
        case A():
            return m  # tpyc: ok
        case _:
            return None


def append_local(k: int32) -> None:
    out: list[A] = []
    m = find(k)
    match m:
        case A(n=v):
            out.append(m)  # tpyc: ok
            print("append_local", v, len(out), out[0].n)
        case None:
            print("append_local none", len(out))


def return_nocopy(k: int32) -> Own[Token] | None:
    m = find_token(k)
    match m:
        case Token():
            return m  # tpyc: ok
        case None:
            return None


def append_nocopy(k: int32) -> None:
    out: list[Token] = []
    m = find_token(k)
    match m:
        case Token(n=v):
            out.append(m)  # tpyc: ok
            print("append_nocopy", v, out[0].n)
        case _:
            print("append_nocopy other")


def take(t: Own[Token]) -> int32:
    return t.n + 1


# the parameter takes the object over
def pass_nocopy(k: int32) -> None:
    m = find_token(k)
    match m:
        case Token():
            print("pass_nocopy", take(m))  # tpyc: ok
        case _:
            print("pass_nocopy other")


def main() -> None:
    for k in [0, 2]:
        r = return_local(k)
        print("return_local", r.n if r is not None else -1)
        append_local(k)
        t = return_nocopy(k)
        print("return_nocopy", t.n if t is not None else -1)
        append_nocopy(k)
        pass_nocopy(k)
