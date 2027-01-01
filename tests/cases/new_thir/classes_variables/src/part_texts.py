# Constants of a class that are texts: declared in any way, each is looked at where it stands in the
# program, also through a call that runs first. What changes or keeps a text has one of its own.
from typing import Final
from tpy import *
from counters import Names


class Card:
    label: Final = "label, long enough for the heap"
    copy: Final = label
    text: str

    def __init__(self, text: str) -> None:
        # In a constructor.
        self.text = Names.view
        self.text += text

    def both(self) -> str:
        # In a method: a constant on both sides, and one on the right of a text that stays.
        return self.label + Names.again + self.text + Card.copy


def card(name: str) -> Own[Card]:
    print("card", name)
    return Card(name)


def show(s: str) -> None:
    print("show", s)


def of_two(a: str, b: str) -> str:
    return a + b


def declared() -> None:
    print("first", Names.first)
    print("again", Names.again)
    print("said", Names.said)
    print("view", Names.view)
    print("same", Names.again == Names.first)
    print("less", Names.view < Card.label)
    show(Card.copy)
    show(Names.view)


def joined() -> None:
    c = Card("!")
    print("both", c.both())
    print("both", Names.first + Names.view)
    print("right", "a " + Names.view)
    text = "b "
    text += Names.again
    # What `text` holds is longer, the constant is as it was.
    text += Names.view
    print("longer", text)
    c.text += Card.label
    print("longer", c.text)
    print("right", c.text + Names.said)


def named(yes: bool) -> str:
    # A view, which is pointed elsewhere.
    name = Names.view
    other = name
    if yes:
        name = Names.said
    print("named", name)
    # One of its own, as it changes.
    own = Names.view
    own += "?"
    print("named", own)
    print("named", other)
    return name


def through_calls() -> None:
    # The call runs first, once; the constant is no part of the object that it gives.
    show(card("a").label)
    print(card("b").copy)
    print(card("c").label == "label")
    # The first is kept while the second call runs.
    print(card("d").label < card("e").copy)
    print(card("f").label + card("g").label)
    show(of_two(card("h").label, card("i").copy))
    name = card("j").label
    print("name", name)
    name = card("k").copy
    print("name", name)
    own = card("l").label
    own += "!"
    print("own", own)
    c = Card("m")
    c.text = card("n").label
    c.text += "?"
    print("field", c.text)


def of_an_object() -> None:
    # Beside it a field: its text ends with the object, so whoever keeps it has a copy.
    text = card("o").text
    show(card("p").text)
    print("text", text)
    print(card("q").text < card("r").text)
    print(card("s").text + card("t").label)


def main() -> None:
    declared()
    joined()
    show(named(True))
    show(named(False))
    through_calls()
    of_an_object()
