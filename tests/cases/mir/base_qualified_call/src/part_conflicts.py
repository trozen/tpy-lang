# MIR conflicts through a base-qualified call warn as their `self.m()` twins do, naming `self`.
# The conflicted bodies are compiled, not run: their C++ would read freed storage.


class Item:
    def __init__(self, n: int) -> None:
        self.n = n


class Bag:
    items: list[Item]

    def __init__(self) -> None:
        self.items = [Item(1)]

    def first(self) -> Item:
        return self.items[0]

    def wipe(self) -> None:
        self.items.clear()

    def absorb(self, it: Item) -> int:
        self.items.clear()
        return it.n

    def hold_and_wipe(self, other: "Bag") -> int:
        it = self.items[0]
        other.items.clear()
        return it.n


class Sack(Bag):
    # move: `super().wipe()` may move the elements `it` refers to, as `self.wipe()` does
    def first_after_wipe(self) -> int:  # tpyc: mir(conflict /replacement/)
        it = self.items[0]
        super().wipe()  # tpyc: warning(/this call may move the elements of 'self.items', but 'it' still refers to them/)
        return it.n

    # move, the `self.wipe()` twin: the same warning
    def first_after_self_wipe(self) -> int:  # tpyc: mir(conflict /replacement/)
        it = self.items[0]
        self.wipe()  # tpyc: warning(/this call may move the elements of 'self.items', but 'it' still refers to them/)
        return it.n

    # borrow returned by the base call, then a mutating call
    def returned_then_wipe(self) -> int:  # tpyc: mir(conflict /replacement/)
        it = super().first()
        self.wipe()  # tpyc: warning(/this call may move the elements of 'self.items', but 'it' still refers to them/)
        return it.n

    def returned_base_then_wipe(self) -> int:  # tpyc: mir(conflict /replacement/)
        it = Bag.first(self)
        Bag.wipe(self)  # tpyc: warning(/this call may move the elements of 'self.items', but 'it' still refers to them/)
        return it.n

    # move, unbound spelling
    def first_after_base_wipe(self) -> int:  # tpyc: mir(conflict /replacement/)
        it = self.items[0]
        Bag.wipe(self)  # tpyc: warning(/this call may move the elements of 'self.items', but 'it' still refers to them/)
        return it.n

    # alias: the argument points into what the call modifies through `self`
    def absorb_first(self) -> int:  # tpyc: mir(conflict /argument_alias/)
        return super().absorb(self.items[0])  # tpyc: warning(/argument 'self.items\[0\]' points into 'self.items', which 'Bag.absorb' modifies through parameter 'self'/)

    # alias, unbound spelling
    def absorb_base(self) -> int:  # tpyc: mir(conflict /argument_alias/)
        return Bag.absorb(self, self.items[0])  # tpyc: warning(/argument 'self.items\[0\]' points into 'self.items', which 'Bag.absorb' modifies through parameter 'self'/)

    # alias, receiver retained: parameter 0 is the argument the warning names (`self`)
    def hold_super(self) -> int:  # tpyc: mir(conflict /argument_alias/)
        return super().hold_and_wipe(self)  # tpyc: warning(/argument 'self' contains 'self.items', which 'Bag.hold_and_wipe' modifies through parameter 'other' while it still uses 'self'/)

    def hold_base(self) -> int:  # tpyc: mir(conflict /argument_alias/)
        return Bag.hold_and_wipe(self, self)  # tpyc: warning(/argument 'self' contains 'self.items', which 'Bag.hold_and_wipe' modifies through parameter 'other' while it still uses 'self'/)


class Keep(Bag):  # tpyc: warning(/Method 'Keep.wipe' hides 'Bag.wipe'/)  # expected static-dispatch warning
    # an override with the opposite effect: `self.wipe()` keeps the items, `super().wipe()` clears
    def wipe(self) -> None:
        pass

    def super_wipe(self) -> int:  # tpyc: mir(conflict /replacement/)
        it = self.items[0]
        super().wipe()  # tpyc: warning(/this call may move the elements of 'self.items', but 'it' still refers to them/)
        return it.n

    def self_wipe(self) -> int:  # tpyc: mir(covered)
        it = self.items[0]
        self.wipe()  # tpyc: ok
        return it.n


def main() -> None:
    s = Sack()
    k = Keep()
    print("conflicts:", len(s.items), k.self_wipe())
