# Same-named classes of two modules: a `@model` class has its own aliases, and
# finds its base, and whether that is a model, by the class the base is.
import plain
import plug
from tplib.json.model import field, model
from tpy import int32


@model
class Item:
    x: int32


# The aliased `Item` of the other module, through its dotted name.
@model
class Sub(plug.Item):
    y: int32 = field(alias="yy")


@model
class Base:
    k: int32 = field(alias="kk")


# An ordinary base named like a model of this module gives no fields.
@model
class OverPlain(plain.Base):  # tpyc: warning(/does not call 'Base.__init__'/)
    c: int32


def main() -> None:
    print("no alias", Item(3).to_json(), Item.from_json('{"x": 4}').x)
    print("own alias", plug.Item(5).to_json())
    print("inherited alias", Sub(6, 7).to_json(), Sub.from_json('{"plugin_key": 8, "yy": 9}').x)
    print("model base", Base(1).to_json())
    print("ordinary base", OverPlain(2).to_json())


main()
