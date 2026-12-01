# Every spelling of a binding behaves as its TPy twin at a protocol or value
# record parameter: what the call writes is what the twin's would.
# Parts: protocol parameters, value record fields, a binding call beside a
# frame open across loop passes, a `@dynamic` protocol slot, a `@readonly`
# member binding's receiver, closures, a `@readonly` binding's borrow
# check, recursive and sibling protocol instantiations, slots decided by
# the declared parameter.
from part_protocols import main as protocols_main
from part_value_fields import main as value_fields_main
from part_loop_frame import main as loop_frame_main
from part_dyn_slot import main as dyn_slot_main
from part_ro_receiver import main as ro_receiver_main
from part_closure import main as closure_main
from part_ro_borrow import main as ro_borrow_main
from part_recursive import main as recursive_main
from part_declared_slot import main as declared_slot_main


def main() -> None:
    protocols_main()
    value_fields_main()
    loop_frame_main()
    dyn_slot_main()
    ro_receiver_main()
    closure_main()
    ro_borrow_main()
    recursive_main()
    declared_slot_main()


main()
