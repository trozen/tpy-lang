# A `match` guard storing a name the subject reads is refused, since TPy may
# compare later cases against the new value (docs/LANGUAGE_FEATURES.md "Walrus order").
from tpy import int32


def classify(active: int32) -> None:
    match active:
        # The guard rebinds `active`, which the subject reads.
        case 1 if (active := 0) == 0:  # tpyc: error(/'active' is assigned with ':=' in a guard of a 'match' whose subject reads 'active'; TPy may compare later cases against the new value; save the subject in another variable and match on that/)
            print("one", active)
        case _:
            print("other", active)


classify(1)
