# `bytes` on the new pipeline, as in the case `text`. This file: a variable of the module that a
# call changes while its value is in use.
from tpy import *
from part_append import append
from part_constants import constants
from part_core import core
from part_places import places
from part_second_names import second_names

G = b"the first text of the module"
LOG = b""
EMPTY: bytes
EMPTY = b""


def replaced(s: bytes) -> bytes:
    """Its parameter is in use after the variable got another value."""
    global G
    G = b"another text of the module, a longer one"
    return s + b"!"


def through(s: bytes) -> bytes:
    # It changes nothing itself.
    replaced(b"")
    return s + b"?"


def note(s: bytes) -> int32:
    global LOG
    # Longer in place: the result goes to the same variable at once.
    LOG += s
    LOG = LOG + b";"
    return len(LOG)


def twice_noted(s: bytes) -> bytes:
    global LOG
    # The second `+` takes over what the first one made; `LOG` is copied once.
    LOG = LOG + s + s
    # To another variable: `LOG` stays.
    other = LOG + b"."
    return other


def noted_inside() -> bytes:
    global LOG
    # The call changes the variable, whose value was read before.
    LOG = LOG + changes_log()
    return LOG


def changes_log() -> bytes:
    global LOG
    LOG = b"gone"
    return b"from the call"


def kept() -> bytes:
    # A second name of a value that a call replaces.
    old = G
    replaced(b"")
    return old + b" / " + G


def look() -> bytes:
    return G


def beside(a: bytes, b: bytes) -> bytes:
    return a + b" / " + b


def show(s: bytes):
    print(s)


def only_shown():
    # A look is enough: nothing that is called here changes `G`.
    old = G
    print(old)
    show(G)
    print(old)


def beside_a_change():
    global G
    G = b"the module's text!"
    # Read before the call changes it.
    print(G == replaced(b"the module's text"))
    G = b"the module's text again"
    print(beside(G, replaced(b"from the call")))


def module_variables():
    global G
    # The call itself replaces the value it is given.
    print(replaced(G))
    G = b"the text of the module again"
    print(through(G))
    G = b"the text of the module once more"
    print(G + replaced(G))
    G = b"the last text of the module"
    print(kept())
    print(note(b"one"))
    print(note(b"two"))
    print(LOG)
    print(twice_noted(b"three"))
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
G += b", longer"
G = G + b"!" + b"?"
L = G
G += b" and longer"
print(L)
print(G)
main()
