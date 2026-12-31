# A field of the function's own object is moved where nobody needs it afterwards, by any name of the
# object. Here: what is moved; `part_kept`, `part_owned`: what stays a copy; the others: both.
from tpy import *
from fixtures import Doc, same
from part_kept import kept
from part_loops import loops
from part_owned import owned
from part_views import views


class Two:
    first: str
    second: str

    def __init__(self, a: str) -> None:
        self.first = a
        # The new object needs `first` only until the store below: moved.
        self.second = self.first
        self.first = "[" + a + "]"


class Turned:
    now: str
    before: str

    def __init__(self, a: str) -> None:
        self.now = a
        print(self.now)
        # In the body of the constructor, by way of a local: both moved.
        t = self.now
        self.now = a + "!"
        self.before = t


def to_a_store(d: Doc, a: str) -> None:
    s = Doc(a + "1", b"raw", 10 ** 20)
    # Of each type the last use.
    d.text = s.text
    d.raw = s.raw
    d.size = s.size


def returned(a: str) -> str:
    s = Doc(a + "2", b"", 0)
    # C++ moves only a whole variable by itself.
    return s.text


def to_plus(a: str) -> str:
    s = Doc(a + "3", b"", 0)
    # `+` makes the text of `s` longer.
    return s.text + "!"


def each_field(d: Two, a: str) -> None:
    s = Two(a + "4")
    # Each field is needed for itself.
    d.first = s.first
    d.second = s.second


def by_another_name(d: Doc, a: str) -> None:
    s = Doc(a + "5", b"", 0)
    q = s
    # Moved out of `s`.
    d.text = q.text


def filled_again(d: Doc, a: str) -> str:
    s = Doc(a + "6", b"", 0)
    q = s
    d.text = s.text
    # What is read below is this text.
    q.text = a + "7"
    return s.text


def to_a_local(a: str) -> str:
    s = Doc(a + "8", b"", 0)
    # `s.text` gets another text before it is read again.
    t = s.text
    s.text = "x"
    return t + s.text


def by_a_call(d: Doc, a: str) -> str:
    s = Doc(a + "9", b"", 0)
    # What the call gives is `s`.
    d.text = same(s).text
    s.text = "y"
    return s.text


def without_a_name(d: Doc, a: str) -> None:
    # Nobody can name the object after the statement.
    d.text = same(Doc(a + "10", b"", 0)).text


def read_by_the_other_operand(a: str) -> str:
    s = Doc(a + "11", b"", 0)
    # `get` reads the field, so it runs first.
    return s.text + s.get()


def on_one_way(d: Doc, a: str, c: bool) -> str:
    s = Doc(a + "12", b"", 0)
    if c:
        # On this way nobody reads it again.
        d.text = s.text
        return "stored"
    return s.text


def moved(a: str) -> None:
    d = Doc("empty", b"", 0)
    to_a_store(d, a)
    print(d.text)
    print(d.raw)
    print(d.size)
    print(returned(a))
    print(to_plus(a))
    w = Two("w")
    each_field(w, a)
    print(w.first)
    print(w.second)
    u = Turned(a)
    print(u.now)
    print(u.before)
    by_another_name(d, a)
    print(d.text)
    print(filled_again(d, a))
    print(d.text)
    print(to_a_local(a))
    print(by_a_call(d, a))
    print(d.text)
    without_a_name(d, a)
    print(d.text)
    print(read_by_the_other_operand(a))
    print(on_one_way(d, a, True))
    print(on_one_way(d, a, False))
    print(d.text)


M = Doc("an object of the module", b"", 0)


def of_the_module(d: Doc) -> None:
    s = M
    # A copy: others may read it.
    d.text = s.text


# At module level only a field of an object without a name: any other may be read by others.
G = same(Doc("of the module, on the heap", b"", 0)).text


def main():
    for i in range(2):
        a = "short"
        if i == 1:
            a = "a text that is on the heap, "
        print(a)
        moved(a)
        kept(a)
        loops(a)
        owned(a)
        views(a)
    print(G)
    d = Doc("empty", b"", 0)
    of_the_module(d)
    print(d.text)
    print(M.text)


main()
