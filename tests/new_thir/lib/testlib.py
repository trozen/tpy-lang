"""What only the test programs use. `print` is an ordinary function here, and
`builtins` passes it on: to a program it is Python's own."""
__tpy__ = {"mod": "native", "cpp_namespace": "tpystd::testlib"}
from tpy import float32, int32, int64, uint8, uint64, dispatch
from tpy.extern import native


@dispatch
@native(cpp_template='std::cout << {0} << "\\n"', transient=True)
def print(x: int32) -> None: ...

@dispatch
@native(cpp_template='std::cout << ::tpy::print_bool({0}) << "\\n"', transient=True)
def print(x: bool) -> None: ...

@dispatch
@native(cpp_template='std::cout << {0} << "\\n"', transient=True)
def print(x: int64) -> None: ...

@dispatch
@native(cpp_template='std::cout << static_cast<int>({0}) << "\\n"', transient=True)
def print(x: uint8) -> None: ...

@dispatch
@native(cpp_template='std::cout << {0} << "\\n"', transient=True)
def print(x: uint64) -> None: ...

@dispatch
@native(cpp_template='std::cout << ::tpy::print_float({0}) << "\\n"', transient=True)
def print(x: float) -> None: ...

@dispatch
@native(cpp_template='std::cout << ::tpy::print_float({0}) << "\\n"', transient=True)
def print(x: float32) -> None: ...

@dispatch
@native(cpp_template='std::cout << {0} << "\\n"', transient=True)
def print(x: int) -> None: ...

@dispatch
@native(cpp_template='std::cout << {0} << "\\n"', transient=True)
def print(x: str) -> None: ...

@dispatch
@native(cpp_template='std::cout << ::tpy::BytesPrinter({0}) << "\\n"', transient=True)
def print(x: bytes) -> None: ...
