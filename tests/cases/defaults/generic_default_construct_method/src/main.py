# A method default of the class's type parameter: `None`, which the body
# replaces by the type's default value.
from tpy import Default, int32, copy, make_default

class Container[T: Default]:
    val: T

    def __init__(self, val: T) -> None:
        self.val = copy(val)

    def get_or_default(self, fallback: T | None = None) -> T:
        if fallback is None:
            return make_default()
        return fallback

def main() -> None:
    c = Container[int32](10)
    print(c.get_or_default())
    print(c.get_or_default(99))

main()
