# A value that may be missing stays open as well: `d.get(k)` at every reader.
from typing import Iterator
from tpy import copy
from fixtures import show, text

# module level
g = {"a": 1}  # tpyc: type(dict[str, int])
print("module", str(g.get("a")), repr(g.get("b")), f"{g.get('a')}")
g["b"] = 5000000000  # tpyc: warning(/promoting variable to int/)
print("module", str(g.get("b")))


class Rates:
    by_name: dict[str, float]

    def __init__(self) -> None:
        q = {"z": 1.5}
        self.by_name = copy(q)
        print("field", str(q.get("z")), str(self.by_name.get("y")))


def texts() -> Iterator[str]:
    d = {"y": 2}  # tpyc: type(dict[str, int])
    yield str(d.get("y"))
    d["y"] = 5000000000  # tpyc: warning(/promoting variable to int/)
    yield repr(d.get("y"))


def readers() -> None:
    d = {"a": 1}  # tpyc: type(dict[str, int])
    show("get", d.get("a"))
    print("get", text(d.get("a")), str(d.get("a")), repr(d.get("z")))
    v = d.get("a")
    print("get", f"{v} {v!r}")
    d["b"] = 5000000000  # tpyc: warning(/promoting variable to int/)
    show("get", d.get("b"))


def of_floats() -> None:
    d = {"a": 1.5}
    show("float", d.get("a"))
    print("float", str(d.get("a")), repr(d.get("z")))


def of_lists() -> None:
    e = {"a": [1]}  # tpyc: type(dict[str, list[int]])
    show("lists", e.get("a"))
    e["a"].append(5000000000)  # tpyc: warning(/promoting variable to int/)
    show("lists", e.get("a"))


# narrowed, then a wider number
def narrowed() -> None:
    d = {"a": 1}  # tpyc: type(dict[str, int])
    v = d.get("a")
    if v is not None:
        show("narrowed", v)
        show("narrowed", v + 1)
    d["a"] = 5000000000  # tpyc: warning(/promoting variable to int/)
    show("narrowed", d)


def main() -> None:
    Rates()
    for t in texts():
        print("yielded", t)
    readers()
    of_floats()
    of_lists()
    narrowed()
