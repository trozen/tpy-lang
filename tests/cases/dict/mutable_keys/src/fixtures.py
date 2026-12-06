# The key type every section shares: hashed and compared on `n` only, so a
# write to `tag` leaves the key where the dict or set filed it.
from __future__ import annotations
from tpy import Own


class K:
    def __init__(self, n: int, tag: int) -> None:
        self.n = n
        self.tag = tag

    def val(self) -> int:
        return self.n

    def bump(self) -> None:
        self.tag += 1

    def __hash__(self) -> int:
        return hash(self.n)

    def __eq__(self, o: K) -> bool:
        return self.n == o.n


def tag_it(k: K) -> int:
    k.tag += 10
    return k.tag


def tags(d: dict[K, str]) -> Own[list[int]]:
    out: list[int] = []
    for k in d:
        out.append(k.tag)
    return out
