# Shared records and callees of the stored_loan_visit_order sections.
from tpy import StrView


class Tok:
    s: StrView

    def __init__(self, x: str) -> None:
        self.s = x


class R:
    v: StrView

    def __init__(self, s: str) -> None:
        self.v = s


class Outer:
    inner: Tok

    def __init__(self, x: str) -> None:
        self.inner = Tok(x)


def setter(t: Tok, x: str) -> None:
    t.s = x


def ident(t: Tok) -> Tok:
    return t


def id_r(x: R) -> R:
    return x


def set_v(t: Tok, v: StrView) -> None:
    t.s = v


def pick(p: Tok, q: Tok) -> Tok:
    return q
