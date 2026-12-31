# `print` as a macro over a writer per kind of value. This file: the C++ of the everyday forms, prints
# of the module's own code, what is evaluated before what, objects. The parts: fields, values, names.
from part_fields import fields
from part_names import names
from part_values import loops, signs, values
from tpy import int32

counter = 0
name = "first"


def add(n: int32) -> int32:
    return n + 1


def everyday() -> None:
    n = 3
    who = "bob"
    # Constants and plain locals are written where they stand.
    print("n =", n, who)
    # The call and the sum can raise, so they run before "next:" and "sum:" are written.
    print("next:", add(n))
    print("sum:", n + 1)
    # The first argument needs no variable: nothing is written before it.
    print(n + 1, "is the sum")


def returned() -> None:
    return print("returned")


def returned_sum(n: int32) -> None:
    # The sum needs a variable, declared where the `return` stood.
    return print("a:", n + 1)


def returned_early(n: int32) -> None:
    if n > 1:
        return print("early:", n + 1)
    print("late:", n)
    return print("end")


def bump() -> int32:
    global counter
    counter += 1
    return counter


def rename() -> str:
    global name
    name = "second"
    print("[renaming]")
    return "r"


def noisy(x: int32) -> int32:
    print("noisy", x)
    return x * 2


def text(s: str) -> str:
    print("text", s)
    return s


def separators(s: str) -> None:
    # Nothing stands between one value and the end, so `sep` is evaluated and not written.
    print(noisy(7), end=text(".\n"), sep=text("!"))
    print(end=text("only\n"), sep=text("dropped"))
    print("one", sep=s)
    print("one", sep=s + s)


def order() -> None:
    # The values that a call changes are the ones from before the call.
    print(counter, bump(), counter)
    print(name, rename(), name)
    print(counter, name)
    print(name, sep=name, end=name + "\n")


class Tag:
    text: str
    n: int32

    def __init__(self, text: str, n: int32) -> None:
        self.text = text
        self.n = n

    def rename(self, text: str) -> str:
        self.text = text + text
        return "r"

    def bump(self) -> "Tag":
        self.n += 1
        return self

    def show(self) -> None:
        # The field is held as it was before the call that assigns it.
        print("show", self.text, self.rename("ab"), self.text)


def objects() -> None:
    tag = Tag("tag", 1)
    tag.show()
    same = tag
    # The call changes the object through its other name.
    print("alias", tag.text, same.rename("cd"), tag.text)
    print("fields", tag.n, tag.bump().n, tag.n, same.bump().text)
    # Moved into a variable that ends with the call: `rename` gives the field another text.
    print("ends", tag.n, sep=tag.text, end=tag.rename("|") + "\n")
    for i in range(2):
        print("loop", i, Tag("new", i).bump().n, tag.bump().n)


everyday()
returned()
returned_sum(1)
returned_early(1)
returned_early(2)
print("module", 1)
print(counter, bump(), counter, bump())
print(name, rename(), name)
print("a", noisy(1), noisy(2))
print(noisy(3), "tail")
print(noisy(5), noisy(6), sep=text("-"), end=text("|\n"))
separators("-")
order()
values()
signs(", ", ";\n")
loops()
objects()
fields("a text")
names()
# A name of the module: `print` is still the builtin after all this.
print("still print")
