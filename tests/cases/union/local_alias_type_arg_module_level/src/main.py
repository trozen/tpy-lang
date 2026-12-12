# A module's own plain union alias as a generic class's type argument at
# module level: the module init and a .cpp-resident generator expression
# both construct `Box[Num]` and print after the header declares `Num`.
class Box[T]:
    def __init__(self, v: T) -> None:
        # Storing a generic `T` warns: an instantiation at a class would copy.
        self.v = v  # tpyc: warning(/may copy/)

    def tag(self) -> int:
        return 7


Num = int | float

n: Num = 1
# Module init: the construction names the alias.
b: Box[Num] = Box[Num](n)  # tpyc: ok
xs = [1, 2]
# Generator expression at module level (its frame lives in the .cpp).
print("top:", b.tag(), sum(Box[Num](n).tag() for _ in xs))  # tpyc: ok


# A signature naming the alias: the header spells the union, the .cpp the alias.
def f(m: Num) -> int:
    return 1


print("f:", f(n))
