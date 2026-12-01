# Base-qualified calls in a member initializer, a property getter and setter, an async body and
# an `@error_return` statement unwrap.
import asyncio

from tpy import ReturnException, error_return, readonly


class Fail(Exception, ReturnException):
    pass


class Base:
    def __init__(self, a: int) -> None:
        self.a = a

    def helper(self, x: int) -> int:
        return x + 10

    @readonly
    def get(self) -> int:
        return self.a

    def set_a(self, v: int) -> None:
        self.a = v

    @error_return(Fail)
    def fallible(self, k: int) -> int:
        if k < 0:
            raise Fail()
        return self.a + k


class Child(Base):
    b: int
    c: int

    # member-initializer arguments (a call on `self` before every field is set is MIR's refusal;
    # a base-initializer argument calling the base runs before the base is built:
    # BUGS.md#base-init-argument-calls-unbuilt-base)
    def __init__(self, x: int) -> None:  # tpyc: mir(uncovered /use of the record before every field is initialized/)
        super().__init__(x + 10)
        self.b = super().helper(x + 1)
        self.c = Base.helper(self, x + 2)

    # property getter and setter bodies
    @property
    def val(self) -> int:  # tpyc: mir(covered)
        return super().get() + Base.get(self)

    # `v` may alias `self.a`, which the first `set_a` call replaces
    @val.setter
    def val(self, v: int) -> None:  # tpyc: mir(conflict /alias_obligation/)
        super().set_a(v)
        Base.set_a(self, v + 1)

    # the `self.set_a(v)` twin: the same conflict
    @property
    def twin(self) -> int:
        return self.a

    @twin.setter
    def twin(self, v: int) -> None:  # tpyc: mir(conflict /alias_obligation/)
        self.set_a(v)
        self.set_a(v + 1)

    # async body: a plain (non-await) base call
    async def run(self, k: int) -> int:  # tpyc: mir(uncovered /async body/)
        a = super().helper(k)
        await asyncio.sleep(0)
        b = Base.helper(self, k + 1)
        return a + b

    # `@error_return` statement unwrap
    @error_return(Fail)
    def twice(self, k: int) -> int:  # tpyc: mir(uncovered /return body/)
        a = super().fallible(k)
        b = Base.fallible(self, k + 1)
        return a + b


def main() -> None:
    c = Child(1)
    print("initializers:", c.a, c.b, c.c)
    print("getter:", c.val)
    c.val = 10
    print("setter:", c.a)
    c.twin = 5
    print("setter twin:", c.twin)
    print("async:", asyncio.run(c.run(2)))
    for k in [2, -1]:
        try:
            v = c.twice(k)
            print("error_return:", v)
        except Fail:
            print("error_return: failed")
