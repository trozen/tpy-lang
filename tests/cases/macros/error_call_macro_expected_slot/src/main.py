# ctx.expected_slot is refused like ctx.expected_type: a call macro expands
# before analysis and cannot see its destination's type.
from slotmac import slot_kind


def main() -> None:
    k: str = slot_kind()  # tpyc: error(/macro 'slot_kind' reads ctx.expected_slot: call macros expand before analysis/)
    print(k)


main()
