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

# With a word before the value that says where it was printed. The word is written before `x` is
# worked out, so `x` must not print anything. All of these go when `print` takes several values.
@dispatch
@native(cpp_template='std::cout << {0} << " " << {1} << "\\n"', transient=True)
def print(at: str, x: int32) -> None: ...

@dispatch
@native(cpp_template='std::cout << {0} << " " << ::tpy::print_bool({1}) << "\\n"', transient=True)
def print(at: str, x: bool) -> None: ...

@dispatch
@native(cpp_template='std::cout << {0} << " " << {1} << "\\n"', transient=True)
def print(at: str, x: int64) -> None: ...

@dispatch
@native(cpp_template='std::cout << {0} << " " << static_cast<int>({1}) << "\\n"', transient=True)
def print(at: str, x: uint8) -> None: ...

@dispatch
@native(cpp_template='std::cout << {0} << " " << {1} << "\\n"', transient=True)
def print(at: str, x: uint64) -> None: ...

@dispatch
@native(cpp_template='std::cout << {0} << " " << ::tpy::print_float({1}) << "\\n"', transient=True)
def print(at: str, x: float) -> None: ...

@dispatch
@native(cpp_template='std::cout << {0} << " " << ::tpy::print_float({1}) << "\\n"', transient=True)
def print(at: str, x: float32) -> None: ...

@dispatch
@native(cpp_template='std::cout << {0} << " " << {1} << "\\n"', transient=True)
def print(at: str, x: int) -> None: ...

@dispatch
@native(cpp_template='std::cout << {0} << " " << {1} << "\\n"', transient=True)
def print(at: str, x: str) -> None: ...

@dispatch
@native(cpp_template='std::cout << {0} << " " << ::tpy::BytesPrinter({1}) << "\\n"', transient=True)
def print(at: str, x: bytes) -> None: ...
