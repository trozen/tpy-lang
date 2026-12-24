"""Per-compilation state access via ``ContextVar``.

``Compiler.compile()`` wraps its body in ``with activate_compiler(self):``;
leaf modules (``typesys``, ``type_def_registry``, ``cpp_names``,
``codegen_cpp.context``) reach the active instance via
``get_current_compiler()`` (soft) or ``require_current_compiler()``
(strict). See ``docs/IR_DESIGN.md`` and the ``Compiler Front-end
Performance`` section of ``CLAUDE.md`` for the
broader migration. Parallel in-process compilation is not yet safe --
``_dynamic_attached_qnames`` (type_def_registry) and the
``_evaluating_send`` / ``_evaluating_sync`` / ``_evaluating_movable``
cycle-guard sets (typesys) remain module-level.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Iterator

if TYPE_CHECKING:
    from .compiler import Compiler
    from .typesys import RenderEnv


_current_compiler: ContextVar["Compiler | None"] = ContextVar(
    "tpyc_current_compiler", default=None
)


@contextmanager
def activate_compiler(compiler: "Compiler") -> Iterator["Compiler"]:
    """Set ``compiler`` as the active instance for the duration of the block.

    Restores the previous value on exit (re-entrant safe).
    """
    token = _current_compiler.set(compiler)
    try:
        yield compiler
    finally:
        _current_compiler.reset(token)


@contextmanager
def rendering(env: "RenderEnv") -> Iterator["RenderEnv"]:
    """Install `env` as the active compiler's render env (how the module
    being lowered or printed spells its types) for the duration of the
    block; restores the previous one on exit. The only writer of
    ``Compiler.render_env``."""
    compiler = require_current_compiler()
    prev = compiler.render_env
    compiler.render_env = env
    try:
        yield env
    finally:
        compiler.render_env = prev


def get_current_compiler() -> "Compiler | None":
    """Return the currently active compiler, or ``None`` if no compilation is in flight."""
    return _current_compiler.get()


def require_current_compiler() -> "Compiler":
    """Return the active compiler; raise if no compilation is in flight.

    Use at call sites that are unreachable outside ``Compiler.compile()``.
    """
    compiler = _current_compiler.get()
    if compiler is None:
        raise RuntimeError(
            "No active compiler. This helper requires an active "
            "Compiler.compile() context."
        )
    return compiler


def compiled_module(name: "str | None") -> "CompiledModule | None":  # noqa: F821
    """The active compilation's module that sema names `name`: the entry
    point for `__main__` (sema's name for it), else the module of that
    name. None outside a compilation or for an unknown name."""
    compiler = _current_compiler.get()
    if compiler is None or not name:
        return None
    return compiler.compiled_module(name)
