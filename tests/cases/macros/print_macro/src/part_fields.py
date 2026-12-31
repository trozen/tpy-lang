# `sep` and `end` that are fields of an object of the function, which somebody still reads: the
# variable of the macro looks at the text, and a move would print something else.
class Doc:
    text: str

    def __init__(self, text: str) -> None:
        self.text = text


def by_two_names(a: str) -> None:
    s = Doc(a + ", which is on the heap")
    q = s
    # `end` reads the text of `sep` by the other name.
    print("x", 1, sep=s.text, end=q.text + "\n")


def in_a_loop(a: str) -> None:
    s = Doc(a + " that each round needs")
    for i in range(2):
        print("x", i, sep=s.text)


def fields(a: str) -> None:
    by_two_names(a)
    in_a_loop(a)
