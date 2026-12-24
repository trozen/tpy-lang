"""Generated programs and the front end's verdict on each (see `survey.py`)."""

from sweeps import arg_family, property_position, ref_sink, tuple_element

SWEEPS = {sweep.name: sweep for sweep in (
    arg_family.SWEEP, ref_sink.SWEEP, property_position.SWEEP, tuple_element.SWEEP)}
