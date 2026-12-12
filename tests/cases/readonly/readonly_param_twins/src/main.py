# A parameter declared readonly by its callable (`@readonly`) and one spelled
# `readonly[...]` are one declaration: each section runs both spellings.
# Overloads and `@dispatch` sets: readonly_param_twins_overloads.
import part_callback_core
import part_callbacks
import part_cb_destinations
import part_conformance
import part_cycle_a
import part_req_callables
import part_requirements
import part_values


def main() -> None:
    part_values.main()
    part_conformance.main()
    part_req_callables.main()
    part_requirements.main()
    part_cycle_a.main()
    part_callbacks.main()
    part_cb_destinations.main()
    part_callback_core.main()


main()
