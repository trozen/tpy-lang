# Imports that rebind nothing CPython's run does not: one declaration
# re-exported by another module, a named import after a library star, and
# a name a compound statement binds and then deletes.
from os import sep
from os.path import sep  # tpyc: ok -- `os` re-exports `os.path`'s `sep`
from math import *  # noqa: F403
from math import sin as cos  # tpyc: ok -- replaces the star's `cos`
if True:
    gone = 3
    del gone
from held import gone  # tpyc: ok -- the `if` leaves no `gone` bound


def main() -> None:
    print("held", sep == "/", cos(0.0), gone)
