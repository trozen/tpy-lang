from tpy import error_return
from .Cart import Cart
from .Fault import Broken as Fault, Low
from .Kind import Kind
from ._tones import Shade
import shop.price
import shop.rate
import shop.mark
import shop.step
from outside import price
# Variables their own module binds again in a block.
from rates import rate, step
from marks import *


def buy(cart: Cart) -> None:
    cart.n += Cart.of(1).n + Cart.STEP


def shade() -> int:
    return Shade.darkest().value


def first() -> str:
    try:
        raise Fault("shop")
    except Fault as e:
        return str(e)


@error_return(Low)
def checked(n: int) -> int:
    if n < 1:
        raise Low("low")
    return n


def guarded(n: int) -> int:
    try:
        return checked(n)
    except Low:
        return -1
