# A package that only imports a class, exception, function or enum beside a
# submodule of that name: its C++ header has no alias of the name (it is a
# namespace), so every use, the package's own included, names the definition.
# A C function of an import cycle is no clash: the header does not declare it.
import ring
import shop
from ring.pulse import beat
from shop import Cart, Fault, Kind, buy, first, guarded, price, shade
from shop.mark import mark_name
from shop.price import currency
from shop.rate import rate_name
from shop.step import step_name


def caught() -> str:
    try:
        raise shop.Fault("main")
    except shop.Fault as e:
        return str(e)


def main() -> None:
    cart = Cart.of(3)
    buy(cart)
    # The package's alias and the submodule's class are one object.
    print("class", cart.n, shop.Cart.of(4).n, shop.Cart.STEP)
    print("exception", caught(), first(), guarded(5), guarded(0))
    print("function", price(2), shop.price(3), currency())
    print("rebound", shop.rate, shop.mark, shop.step, rate_name(), mark_name(), step_name())
    print("enum", Kind.BIG.name, shop.Kind.SMALL.value)
    # An enum's methods are in a class of the private submodule.
    print("private enum", shade(), shop.Shade.darkest().value)
    print("c cycle", beat(7), ring.base())


main()
