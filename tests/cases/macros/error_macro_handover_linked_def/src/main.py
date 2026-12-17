# A def a class macro hands over carrying an overload link it set by hand is
# refused where it is handed over, at the class.
from tpy import int32
from linkmac import add_linked


@add_linked
class Holder:  # tpyc: error(/^macro 'add_linked' sets an overload link on 'get'; write @overload on the def in the quoted source instead$/)
    def __init__(self) -> None:
        pass


print(Holder().get())
