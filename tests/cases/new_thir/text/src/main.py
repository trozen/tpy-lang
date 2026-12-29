# `str` on the new pipeline. This file: a variable of the module that a call changes while its text
# is in use. Texts that could be shared are longer than 15 bytes: C++ frees nothing for shorter ones.
from tpy import *
from part_append import append
from part_constants import constants
from part_core import core
from part_places import places
from part_second_names import second_names

G = "the first text of the module"
LOG = ""
EMPTY: str
EMPTY = ""


def replaced(s: str) -> str:
    """Its parameter is in use after the variable got another text."""
    global G
    G = "another text of the module, a longer one"
    return s + "!"


def through(s: str) -> str:
    # It changes nothing itself.
    replaced("")
    return s + "?"


def note(s: str) -> int32:
    global LOG
    # Longer in place: the result goes to the same variable at once.
    LOG += s
    LOG = LOG + ";"
    return len(LOG)


def twice_noted(s: str) -> str:
    global LOG
    # The second `+` takes over what the first one made; `LOG` is copied once.
    LOG = LOG + s + s
    # To another variable: `LOG` stays.
    other = LOG + "."
    return other


def noted_inside() -> str:
    global LOG
    # The call changes the variable, whose text was read before.
    LOG = LOG + changes_log()
    return LOG


def changes_log() -> str:
    global LOG
    LOG = "gone"
    return "from the call"


def kept() -> str:
    # A second name of a text that a call replaces.
    old = G
    replaced("")
    return old + " / " + G


def look() -> str:
    return G


def beside(a: str, b: str) -> str:
    return a + " / " + b


def show(s: str):
    print(s)


def only_shown():
    # A look is enough: nothing that is called here changes `G`.
    old = G
    print(old)
    show(G)
    print(old)


def beside_a_change():
    global G
    G = "the module's text!"
    # Read before the call changes it.
    print(G == replaced("the module's text"))
    G = "the module's text again"
    print(beside(G, replaced("from the call")))


def module_variables():
    global G
    # The call itself replaces the text it is given.
    print(replaced(G))
    G = "the text of the module again"
    print(through(G))
    G = "the text of the module once more"
    print(G + replaced(G))
    G = "the last text of the module"
    print(kept())
    print(note("one"))
    print(note("two"))
    print(LOG)
    print(twice_noted("three"))
    print(noted_inside())
    print(len(EMPTY))
    G = G
    print(G)
    # On both sides, so it is copied.
    G = G + G
    print(G)
    # The call reads it, and gives a new one: `G` is longer in place.
    G = G + look()
    print(G)


def main():
    core()
    append()
    constants()
    places()
    second_names()
    module_variables()
    only_shown()
    beside_a_change()


# The module's own statements. `L` keeps what `G` was, as it is a variable of its own.
G += ", longer"
G = G + "!" + "?"
L = G
G += " and longer"
print(L)
print(G)
main()
