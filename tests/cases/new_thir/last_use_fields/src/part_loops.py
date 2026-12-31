# What the next round needs, and the variable that a loop counts in.
from tpy import *
from fixtures import Doc


def in_each_round(d: Doc, a: str) -> None:
    for i in range(3):
        s = Doc(a + "1", b"", 0)
        # Each round has a new object: moved.
        d.text = s.text


def filled_again(d: Doc, a: str) -> None:
    s = Doc(a + "2", b"", 0)
    for i in range(3):
        d.text = s.text
        print(d.text)
        # The next round reads this text, so the one above is moved.
        s.text = a + "3"


def filled_on_one_way(d: Doc, a: str) -> None:
    s = Doc(a + "4", b"", 0)
    for i in range(3):
        # A copy: the first round goes on without a new text.
        d.text = s.text
        print(d.text)
        if i == 0:
            continue
        s.text = a + "5"


def needed_again(d: Doc, a: str) -> None:
    s = Doc(a + "6", b"", 0)
    for i in range(3):
        # A copy.
        d.text = s.text
        print(d.text)


def last_round(d: Doc, a: str) -> None:
    s = Doc(a + "7", b"", 0)
    while True:
        # Behind this no round comes: moved.
        d.text = s.text
        break


def longer(a: str) -> str:
    s = Doc(a + "8", b"", 0)
    q = s
    for i in range(3):
        # The same object by another name: the next round reads the new text.
        q.text = s.text + "!"
    return s.text


def counts(d: Doc, n: int) -> None:
    for i in range(n, n + 3):
        # A copy: the loop goes on from this number.
        d.size = i
        print(d.size)


def leaves(d: Doc, n: int) -> None:
    for i in range(n, n + 5):
        if i % 4 == 3:
            # The loop ends here, so nobody adds to `i` any more: moved.
            d.size = i
            break


def goes_on(d: Doc, n: int) -> None:
    for i in range(n, n + 5):
        if i % 4 == 3:
            # A copy, as the next round comes.
            d.size = i
            continue
        print(i)


def loops(a: str) -> None:
    print("loops")
    d = Doc("empty", b"", 0)
    in_each_round(d, a)
    print(d.text)
    filled_again(d, a)
    filled_on_one_way(d, a)
    needed_again(d, a)
    last_round(d, a)
    print(d.text)
    print(longer(a))
    n: int = 10 ** 20
    counts(d, n)
    leaves(d, n)
    print(d.size)
    goes_on(d, n)
    print(d.size)
