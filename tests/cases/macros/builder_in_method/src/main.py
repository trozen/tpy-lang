# Variant of cases/macros/builder_method_body that places the builder
# trace inside a user record's method. Regression guard for two things:
# (1) the close-time expansion's method walk firing on a real user method
# body; (2) out-of-line method-body codegen letting the inline reference
# to a synth record (`__tpy_builder_counter_1`) compile even though the
# synth record is declared after `Holder` in the .hpp.
from tpy import int32
from _method_builder import Counter


class Holder:
    def make(self) -> int32:
        c = Counter()
        c.add(7)
        c.add(35)
        res = c.build()
        return res.total()


def main() -> int32:
    h = Holder()
    print(h.make())
    return 0


main()
