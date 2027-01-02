# A property store in an arm is the setter's call: one that may write the
# subject's storage warns as the method call does, one that writes nothing of
# its receiver does not. Runtime takes the arm that stores nothing.
from tpy import int32


class Dog:
    items: list[int32]

    def __init__(self) -> None:
        self.items = [1, 2, 3]


class Cat:
    age: int32

    def __init__(self, age: int32) -> None:
        self.age = age


class Holder:
    pet: Dog | Cat

    def __init__(self) -> None:
        self.pet = Cat(7)

    @property
    def age(self) -> int32:
        return 0

    @age.setter
    def age(self, v: int32) -> None:
        self.pet = Cat(v)

    @property
    def seen(self) -> int32:
        return 0

    @seen.setter
    def seen(self, v: int32) -> None:
        print("seen", v)


def writing(h: Holder) -> None:
    match h.pet:
        case Dog(items=lst):
            h.age = 9  # tpyc: warning(/'h.pet' may be mutated by 'age\(\)'/)
            print(len(lst))
        case Cat(age=a):
            print("cat", a)


def only_reading(h: Holder) -> None:
    match h.pet:
        case Dog(items=lst):
            h.seen = 1  # tpyc: ok
            print(len(lst))
        case Cat(age=a):
            print("cat seen", a)


def main() -> None:
    writing(Holder())
    only_reading(Holder())


main()
