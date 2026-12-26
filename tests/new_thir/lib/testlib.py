"""What only the test programs use. `print` is an ordinary function here, and
`builtins` passes it on: to a program it is Python's own."""
__tpy__ = {"mod": "native", "cpp_namespace": "tpystd::testlib"}
from tpy import int32, dispatch
from tpy.extern import native


@dispatch
@native(cpp_template='std::cout << {0} << "\\n"')
def print(x: int32) -> None: ...

@dispatch
@native(cpp_template='std::cout << ::tpy::print_bool({0}) << "\\n"')
def print(x: bool) -> None: ...
