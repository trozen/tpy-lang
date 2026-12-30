# Names that would mean something else in C++, where the fields and methods of a class hide what
# the module has, and names that C++ keeps for itself.
from tpy import *

count = 10
total = 20


class A:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Counts:
    count: int32
    A: int32

    def __init__(self, A: int32) -> None:
        # The variable of the module, not the field.
        self.count = count
        self.A = A

    def get(self) -> int32:
        return count + 1

    def total(self) -> int32:
        return total + self.count

    # The class of the module, not the field.
    def add(self, a: A) -> int32:
        a.n += 1
        return A(self.A).n + a.n

    def local(self) -> int32:
        count = 3
        return count + self.count

    def new(self) -> "Counts":
        self.count += 1
        return self


class Words:
    std: int32
    tpy: int32
    int: int32
    text: str

    def __init__(self, std: int32, text: str) -> None:
        self.std = std
        self.tpy = std + 1
        self.int = std + 2
        self.text = text

    def delete(self) -> int32:
        self.std += self.int
        return self.std


def with_parameter(A: int32, c: Counts) -> int32:
    c.count += A
    return c.count


def made(A: int32) -> Own[Counts]:
    return Counts(A)


class empty:
    def __init__(self) -> None:
        pass

    def one(self) -> int32:
        return 1


# The next three are a type and two macros of C, which C++ would put in the place of the names.
class int32_t:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def next(self) -> "int32_t":
        self.n += 1
        return self


class EOF:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def plus(self, by: int32_t) -> int32:
        self.n += by.n
        return self.n


class NULL:
    n: int32

    def __init__(self) -> None:
        self.n = 7


def fields_and_methods() -> None:
    c = Counts(5)
    c.count = 3
    # Each method reads the variable of the module, whose name a field or method has, too.
    print("get", c.get())
    print("count", c.count)
    print("total", c.total())
    a = A(1)
    # `A` is a field of `Counts` and a class.
    print("add", c.add(a))
    print("add", a.n)
    # A variable of the method hides both.
    print("local", c.local())
    # `new` is a word of C++.
    print("new", c.new().new().count)
    print("with_parameter", with_parameter(2, c))
    print("made", made(9).A)


def words_of_cpp() -> None:
    w = Words(1, "text")
    v = w
    # `delete` changes `std`, which the other name shows.
    print("delete", v.delete())
    print("std", w.std)
    print("tpy", w.tpy)
    print("text", w.text)
    # A class in small letters, as a function of C++ is called.
    print("empty", empty().one())


def names_of_c() -> None:
    a = int32_t(1)
    # Second names, to see that these are objects like others.
    b = a.next()
    e = EOF(5)
    f = e
    print("names_of_c", f.plus(b))
    print("names_of_c", e.n + a.n)
    n = NULL()
    n.n += 1
    print("names_of_c", n.n)


def main() -> None:
    fields_and_methods()
    words_of_cpp()
    names_of_c()
    print("module", count)


main()
