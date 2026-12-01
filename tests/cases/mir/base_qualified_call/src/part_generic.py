# Base-qualified calls on a generic base: `this->Box<...>::get()` and the generic method form
# `this->Box<...>::template tag<std::string>(...)`.


class Box[T]:
    def __init__(self, v: T) -> None:
        # storing a type parameter may copy, which TPy shows
        self.v = v  # tpyc: warning(/may copy T into field/)

    def get(self) -> T:
        return self.v

    def tag[U](self, u: U) -> U:
        return u


class Labeled[T](Box[T]):  # tpyc: warning(/Method 'Labeled.get' hides 'Box.get'/)  # expected static-dispatch warning
    def __init__(self, v: T, alt: T) -> None:
        super().__init__(v)
        # storing a type parameter may copy, which TPy shows
        self.alt = alt  # tpyc: warning(/may copy T into field/)

    # the override answers its own field, so a base call that reached it would print `alt`
    def get(self) -> T:
        return self.alt

    # generic base: a class template argument in the qualifier
    def super_get(self) -> T:  # tpyc: mir(uncovered /generic body/)
        return super().get()

    def base_get(self) -> T:  # tpyc: mir(uncovered /generic body/)
        return Box.get(self)

    # generic method: the qualifier names the member template through `template`
    def tagged(self) -> str:  # tpyc: mir(uncovered /generic body/)
        return super().tag("t") + Box.tag(self, "u")


def main() -> None:
    lb = Labeled(5, 6)
    print("generic:", lb.get(), lb.super_get(), lb.base_get(), lb.tagged())
