# An imported str alias as `_` beside a local int32 alias of its name.
from __future__ import annotations

from defs import Text as _
from tpy import int32

type Text = int32


def ident(s: _) -> _:  # `_` is the imported str alias
    return s


def main() -> None:
    print("_ str:", ident("text"))
