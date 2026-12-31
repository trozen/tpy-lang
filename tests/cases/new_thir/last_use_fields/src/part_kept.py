# Fields that somebody still needs, by whatever name: the first store or `+` in each function copies
# the field. A move would print something else, but where a section says that only the C++ shows it.
from tpy import *
from fixtures import Doc, pick, same


class Pair:
    first: str
    second: str

    def __init__(self, a: str) -> None:
        self.first = a + ", built"
        # The object lives on after the constructor.
        self.second = self.first


class Halfway:
    first: str
    second: str

    def __init__(self, a: str, k: int32) -> None:
        self.first = a + ", halfway"
        self.second = ""
        # The object lives on after the `return`, too.
        self.second = self.first
        if k == 0:
            return
        self.first = "x"


def read_later(d: Doc, a: str) -> str:
    s = Doc(a + "1", b"", 0)
    d.text = s.text
    return s.text


def by_another_name(d: Doc, a: str) -> str:
    s = Doc(a + "2", b"", 0)
    q = s
    d.text = s.text
    return q.text


def by_a_method(d: Doc, a: str) -> str:
    s = Doc(a + "3", b"", 0)
    d.text = s.text
    return s.get()


def by_a_call(d: Doc, a: str) -> str:
    s = Doc(a + "4", b"", 0)
    d.text = same(s).text
    return s.text


def whole(d: Doc, a: str) -> Own[Doc]:
    s = Doc(a + "5", b"", 0)
    d.text = s.text
    return s


def one_of_two(d: Doc, a: str, c: bool) -> str:
    s = Doc(a + "6", b"", 0)
    t = Doc(a + "7", b"", 0)
    q = s
    if c:
        q = t
    d.text = s.text
    # This may be the other one, so `s` may still have its text.
    q.text = "new"
    return s.text


def own_or_given(d: Doc, given: Doc, a: str, c: bool) -> str:
    s = Doc(a + "19", b"", 0)
    q = s
    if c:
        q = given
    d.text = s.text
    # This may be the object that is given, so `s` may still have its text.
    q.text = "changed"
    return s.text


def through_one_of_two(d: Doc, a: str, c: bool) -> str:
    s = Doc(a + "8", b"", 0)
    t = Doc(a + "9", b"", 0)
    d.text = pick(s, t, c).text
    return s.text


def itself(a: str) -> str:
    s = Doc(a + "10", b"", 0)
    q = s
    # A text that is moved into itself is empty.
    q.text = s.text
    return s.text


def maybe_itself(a: str, c: bool) -> str:
    s = Doc(a + "11", b"", 0)
    t = Doc(a + "12", b"", 0)
    pick(s, t, c).text = s.text
    return s.text + t.text


def plus_maybe_itself(a: str, c: bool) -> str:
    s = Doc(a + "17", b"", 0)
    t = Doc(a + "18", b"", 0)
    # `t` may get the result, and then `s` still has its text.
    pick(s, t, c).text = s.text + "!"
    return s.text + t.text


def twice(a: str) -> str:
    s = Doc(a + "13", b"", 0)
    return s.text + s.text


def shown(d: Doc, s: str) -> Doc:
    print(s)
    return d


def in_the_same_statement(d: Doc, a: str) -> None:
    s = Doc(a + "14", b"", 0)
    # Only careful: C++ takes the text after the call that finds the place, so only the C++ shows it.
    shown(d, s.text).text = s.text


def of_what_is_given(d: Doc, s: Doc) -> None:
    d.text = s.text


def for_reading(d: readonly[Doc]) -> readonly[Doc]:
    return d


def readonly_by_a_call(a: str) -> str:
    s = Doc(a + "15", b"", 0)
    # C++ would copy from what it may only read, `std::move` or not. Only the C++ shows it.
    return for_reading(s).text


def readonly_by_a_name(d: Doc, a: str) -> None:
    s = Doc(a + "16", b"", 0)
    q: readonly[Doc] = s
    # The same.
    d.text = q.text


def kept(a: str) -> None:
    print("kept")
    d = Doc("empty", b"", 0)
    print(Pair(a).first)
    print(Pair(a).second)
    for k in range(2):
        h = Halfway(a, k)
        print(h.first)
        print(h.second)
    print(read_later(d, a))
    print(by_another_name(d, a))
    print(by_a_method(d, a))
    print(by_a_call(d, a))
    print(whole(d, a).text)
    print(d.text)
    print(one_of_two(d, a, True))
    print(one_of_two(d, a, False))
    print(d.text)
    print(own_or_given(d, Doc("", b"", 0), a, True))
    print(own_or_given(d, Doc("", b"", 0), a, False))
    print(d.text)
    print(through_one_of_two(d, a, True))
    print(through_one_of_two(d, a, False))
    print(d.text)
    print(itself(a))
    print(maybe_itself(a, True))
    print(maybe_itself(a, False))
    print(plus_maybe_itself(a, True))
    print(plus_maybe_itself(a, False))
    print(twice(a))
    in_the_same_statement(d, a)
    print(d.text)
    e = Doc(a, b"", 0)
    of_what_is_given(d, e)
    print(e.text)
    print(readonly_by_a_call(a))
    readonly_by_a_name(d, a)
    print(d.text)
