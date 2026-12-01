# The records one builder expansion emits are solved as one group when it
# ends, with their macro-spelled names resolved first.
from tpy import int32, Copyable, Own, Send
from _trait_builders import BoundConfig, MarkerConfig, NamedConfig, StagedConfig

type M[T] = Send[T]
type Tree[T] = Send[T] | list[Tree[T]]


class Parcel[T: Copyable]:
    def __init__(self, v: T) -> None:
        # The field stores its own copy of a reference-type T (CPython
        # would share it): the warning names that copy.
        self.v = v  # tpyc: warning(/may copy T into field if not a value type/)


class Recipe:
    @staticmethod
    def get() -> Own[Parcel[int32]]:
        return Parcel(34)


class Plain:
    n: int32

    def __init__(self) -> None:
        self.n = 3


def need_send[T: Send](tag: str, v: T) -> None:
    print(tag, "ok")


class SendParcel[T: Send]:
    def __init__(self, v: T) -> None:
        # The field stores its own copy of a reference-type T (CPython
        # would share it): the warning names that copy.
        self.v = v  # tpyc: warning(/may copy T into field if not a value type/)


class SendRecipe:
    @staticmethod
    def get() -> Own[SendParcel[int32]]:
        return SendParcel(34)


class Marked:
    @staticmethod
    def get() -> M[tuple[Plain, int32]]:
        pair = (Plain(), 1)
        return pair


class Treed:
    @staticmethod
    def get() -> Own[Tree[int32]]:
        return 34


# A module-level expansion: the bound check of `SendParcel[list[Wrap]]`, which
# its record's method spells, waits for the group's solve and reads the
# group's names, as inside a function.
top = BoundConfig("SendRecipe")
top.add("mode", "fast")
top_cfg = top.build()  # tpyc: ok

# Holders spelled through a Send marker kept over a class of this module and
# through a recursive alias over `Send[T]`: rebuilt inside the group without
# asking the traits of the records it has not solved yet.
marked = MarkerConfig()
marked.add("kind", "marked")
marked_cfg = marked.build()  # tpyc: ok


# Two bodies' expansions: the second names the record the first emitted,
# published when the first expansion ended (its trait is not asked inside
# the second expansion: BUGS.md#builder-trait-query-same-group).
def stage_early() -> None:
    early = StagedConfig("early")
    early.add("stage", "early")
    cfg = early.build()
    print("staged:", cfg.stage)


def stage_late() -> None:
    late = StagedConfig("late")
    late.add("stage", "late")
    cfg = late.build()
    held = make_late()
    need_send("staged:", held)  # tpyc: ok
    print("staged:", cfg.stage, held.e.a)


def main() -> None:
    # An emitted record's method spells `Parcel[list[Wrap]]`: the bound
    # check on its own record waits for the group's solve.
    bound = BoundConfig()
    bound.add("host", "localhost")
    cfg = bound.build()  # tpyc: ok
    print("bound:", cfg.host)
    # A field spelled `types.named("Plain")` is Send like `Plain` itself.
    named = NamedConfig()
    named.add("port", "8080")
    cfg2 = named.build()
    b = make_bare()
    need_send("named:", b)  # tpyc: ok
    print("named:", cfg2.port, b.p.n)
    print("module-level bound:", top_cfg.mode)
    print("module-level markers:", marked_cfg.kind)
    stage_early()
    stage_late()


main()
