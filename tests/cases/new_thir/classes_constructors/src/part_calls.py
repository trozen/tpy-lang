# What a constructor or a method is given: defaults, arguments by name, and a new object in the middle
# of an expression that changes what the object was made from.
from tpy import *


class Box:
    n: int32
    name: str

    def __init__(self, n: int32, name: str = "no name", more: int32 = 3) -> None:
        self.n = n + more
        self.name = name

    def add(self, by: int32 = 1, times: int32 = 1) -> int32:
        self.n += by * times
        return self.n


class Text:
    text: str

    def __init__(self, text: str) -> None:
        self.text = text


class Of:
    n: int32

    def __init__(self, b: Box) -> None:
        self.n = b.n


class Both:
    a: int32
    b: str

    def __init__(self, t: Text) -> None:
        # `length` is done before `renamed` changes the text that the new object got.
        self.a = length(Text(t.text)) + renamed(t)
        self.b = t.text


class Tree:
    n: int32
    name: str

    # It calls `grow` and `grow` makes a `Tree`: the two and `Ring` below run each other.
    def __init__(self, n: int32) -> None:
        self.n = n
        self.name = "a tree, long enough for the heap"
        if n > 0:
            # The text is copied before the call, which changes it.
            seen(self.name, grow(self, n - 1))


class Ring:
    n: int32

    # The tree is the caller's, unlike `self`.
    def __init__(self, t: Tree, n: int32) -> None:
        self.n = n
        t.n += 100
        self.again(t)

    def again(self, t: Tree) -> None:
        t.name = "in a ring, long enough for the heap"
        if self.n > 0:
            self.n = grow(t, self.n - 1)


def grow(t: Tree, n: int32) -> int32:
    t.n += 10
    t.name = "grown, long enough for the heap"
    if n > 1:
        Ring(t, n - 1)
    return Tree(n).n


def seen(name: str, n: int32) -> None:
    print("each other", name)
    print("each other", n)


def say(n: int32) -> int32:
    print("say", n)
    return n


def length(t: Text) -> int32:
    return len(t.text)


def renamed(t: Text) -> int32:
    t.text = "?"
    return 1


def given(b: Box) -> Box:
    b.n += 1
    return b


def of(o: Of, n: int32) -> int32:
    return o.n + n


def calls() -> None:
    # Defaults, and arguments by name in another order.
    print("default", Box(1).n)
    print("default", Box(1).name)
    b = Box(more=say(10), n=say(1))
    print("by name", b.n)
    print("by name", b.add(times=2, by=5))
    print("by name", b.add())
    made_inside()
    each_other()


def each_other() -> None:
    t = Tree(3)
    print("each other", t.n)
    seen(t.name, grow(t, 2))
    # Both the number and the text are read before the constructor changes them.
    seen(t.name, t.n + Ring(t, 2).n)
    print("each other", t.n)
    print("each other", t.name)


def made_inside() -> None:
    t = Text("a text, long enough for the heap")
    # The new object is made from a field of the parameter.
    e = Both(t)
    print("one field", e.a)
    print("one field", e.b)
    b = Box(5)
    # A new object is made whenever the condition is asked, before `b.n` is read.
    while of(Of(given(b)), b.n) < 24:
        b.n += 1
    print("one object", b.n)
