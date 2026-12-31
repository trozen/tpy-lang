"""What `print` writes with: the text of a value, then the text after it."""
__tpy__ = {"mod": "native", "cpp_namespace": "tpystd::print"}
from tpy import Stringable, dispatch, readonly
from tpy.extern import native


# Each writes at once and keeps nothing: `transient`.
@dispatch
@native(cpp_template="std::cout << {0} << {1}", transient=True)
def _print_item(x: str, after: str) -> None: ...

@dispatch
@native(cpp_template="std::cout << ::tpy::BytesPrinter({0}) << {1}", transient=True)
def _print_item(x: bytes, after: str) -> None: ...

@dispatch
@native(cpp_template="std::cout << ::tpy::print_bool({0}) << {1}", transient=True)
def _print_item(x: bool, after: str) -> None: ...

@dispatch
@native(cpp_template="std::cout << ::tpy::ValuePrinter({0}) << {1}", transient=True)
def _print_item(x: readonly[Stringable], after: str) -> None: ...

# A Ctrl-C under a print loop raises here.
@native("::tpy::check_signals", transient=True, checks_signals=True)
def _print_done() -> None: ...
