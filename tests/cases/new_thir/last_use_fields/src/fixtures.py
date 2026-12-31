# The class that all parts use, and functions that say which object or read one.
from tpy import *


class Doc:
    text: str
    raw: bytes
    size: int

    def __init__(self, text: str, raw: bytes, size: int) -> None:
        self.text = text
        self.raw = raw
        self.size = size

    def get(self) -> str:
        return self.text  # tpyc: warning(/returns a copy of str field 'self.text'/)


def same(d: Doc) -> Doc:
    return d


def pick(a: Doc, b: Doc, first: bool) -> Doc:
    if first:
        return a
    return b


def louder(s: str) -> str:
    return s + "!"
