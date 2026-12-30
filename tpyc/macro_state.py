"""Per-execution-context state of macro runs, light enough for the macro
loader to import.

ContextVars rather than module globals or fields of the `ast` builder: a
macro module reaches `ast.fresh_tmp` through the shared `ast` singleton,
and each compile (a thread, a forked compile server's request) sees only
the allocator of the module it is analyzing."""
from __future__ import annotations

from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .diagnostics import SemanticError

# The allocator `ast.fresh_tmp` mints from, set by the analyzer around the
# passes that run macros; NOW while class macros run, whose generated names
# are members the class registers at once.
CURRENT: ContextVar[Any] = ContextVar("tpyc_name_allocator", default=None)
NOW: ContextVar[bool] = ContextVar("tpyc_name_now", default=False)
# Set while a builder macro's method runs: `ast.fresh_tmp` there returns
# the allocator's spelling as a string, as the builder's
# `fresh_module_name` / `emit_function` deal in strings.
BUILDER_TMP: ContextVar[bool] = ContextVar("tpyc_builder_tmp", default=False)
# Set while a macro's Python code runs: a generated name may not become text.
MACRO_RUNNING: ContextVar[bool] = ContextVar("tpyc_macro_running",
                                             default=False)
# The macro whose callback runs (a field helper by its own name), or the macro
# module being imported, as an error about it names it.
MACRO_NAME: ContextVar[str] = ContextVar("tpyc_macro_name", default="")


class MacroError(Exception):
    """Raised by macro code to report a compile error.

    The macro infrastructure catches this and converts it to a SemanticError
    with the appropriate source location. If ``loc`` is provided, it overrides
    the default location (the class a class macro decorates, the def a
    function macro decorates -- or its class when the def has no line --, the
    call a builder step or call macro runs at).
    """
    def __init__(self, msg: str, loc: Any = None) -> None:
        super().__init__(msg)
        self.loc = loc

    def compile_error(self, loc: Any) -> 'SemanticError':
        """The error of the program, at `loc` where the macro gave no place."""
        # In here: `diagnostics` imports the parse nodes, which import this module.
        from .diagnostics import SemanticError
        return SemanticError(str(self), self.loc or loc)


class MacroNotSupportedYet(MacroError):
    """Raised by macro code for valid Python that the macro has no code for
    yet. The message is a noun phrase, `log() with 'level='`: the program
    gets "compiling log() with 'level=' is not supported yet"."""

    def compile_error(self, loc: Any) -> 'SemanticError':
        from .diagnostics import NotSupportedYet
        return NotSupportedYet(str(self), self.loc or loc)


class MacroMisuseError(MacroError):
    """A macro used what it holds in a way no macro may: the error is about
    the macro, never an outcome of what it decides."""


class builder_running:
    """Context manager: a builder macro's method runs meanwhile."""

    def __enter__(self) -> None:
        self._token = BUILDER_TMP.set(True)

    def __exit__(self, *_exc: Any) -> None:
        BUILDER_TMP.reset(self._token)


class macro_running:
    """Context manager: a macro's own code runs meanwhile."""

    def __enter__(self) -> None:
        self._token = MACRO_RUNNING.set(True)

    def __exit__(self, *_exc: Any) -> None:
        MACRO_RUNNING.reset(self._token)
