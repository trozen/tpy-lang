# A star after a named import of the declaration it copies.
from os.path import sep
from os import *  # tpyc: ok -- `os` exports `os.path`'s `sep`


def main() -> None:
    print("star os", sep == "/")
