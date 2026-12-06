# A union local first declared inside a branch and later reassigned
# (`pet3 = copy(pet)` twice) needs a function-scope pointer-union slot, a
# placement the branch-declaration rows do not spell, so its first binding
# is rejected (`decl.branch_ptr_union`,
# BUGS.md#branch-first-ptr-union-rebind-rejects).
from tpy import copy


class Dog:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


class Cat:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


def show(c: Cat) -> None:
    pet: Dog | Cat = c
    if isinstance(pet, Cat):
        pet3 = copy(pet)  # tpyc: error(/decl.branch_ptr_union/)
        pet3 = copy(pet)
        print(isinstance(pet3, Cat))


def main() -> None:
    show(Cat("m"))


main()
