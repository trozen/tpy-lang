"""
TurboPython Macro Module Loader

Discovers and loads ``"mod": "macro"`` modules via CPython during
compilation. Macro modules are NOT compiled to C++ -- they run at compile
time only.
"""

from __future__ import annotations

import importlib.util
import inspect
import sys
import typing
from pathlib import Path
from typing import Any, Callable

import builtins as _builtins_module

from . import macro_api as _macro_api
from .build_cache import capture_input
from .macro_state import builder_running, macro_running
from .facts import FactError
from .parse.module_settings import read_source_settings
from .parse.nodes import MacroBlock, ParseError, TpyExpr, TpyStmt


# ---------------------------------------------------------------------------
# Macro module import/builtin restrictions
# ---------------------------------------------------------------------------
# Soft restrictions to keep macro modules on the stable tpyc.macro_api surface.
# NOT a security sandbox -- Python cannot be fully sandboxed via __builtins__.
# The goal is forward compatibility: when the compiler is self-hosted, macro
# code will run in a VM where only the macro_api surface is available.

# Modules that macro code is allowed to import.
_ALLOWED_IMPORTS: frozenset[str] = frozenset({
    "tpyc.macro_api",
})

# Builtins that are NOT available in macro modules.
_BLOCKED_BUILTINS: frozenset[str] = frozenset({
    "open", "exec", "eval", "compile",
    "input", "breakpoint", "exit", "quit",
    "memoryview",
})

_original_import = _builtins_module.__import__


def _make_restricted_import(
    module_name: str, registry: "MacroRegistry",
) -> Callable:
    """Create a restricted __import__ for a macro module."""
    def _restricted_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if not name:
            raise ImportError(
                f"Macro module '{module_name}' cannot use relative imports"
            )
        for allowed in _ALLOWED_IMPORTS:
            if name == allowed or name.startswith(allowed + "."):
                return _original_import(name, *args, **kwargs)
        # Try resolving as another macro module from lib search paths
        mod = registry._resolve_macro_import(name)
        if mod is not None:
            return mod
        raise ImportError(
            f"Macro module '{module_name}' cannot import '{name}' "
            f"-- only tpyc.macro_api and other macro modules are allowed"
        )
    return _restricted_import


def _make_restricted_builtins(
    module_name: str, registry: "MacroRegistry",
) -> dict[str, Any]:
    """Create a restricted __builtins__ dict for a macro module."""
    restricted = {
        k: v for k, v in _builtins_module.__dict__.items()
        if k not in _BLOCKED_BUILTINS
    }
    restricted["__import__"] = _make_restricted_import(module_name, registry)
    return restricted


class MacroImportSettingsError(Exception):
    """A malformed `__tpy__` in a module a macro module imports. Carried out
    of the importing module's CPython exec unwrapped, so the compiler reports
    it against the imported module's own path and line."""
    def __init__(self, error: ParseError, module_name: str, path: Path) -> None:
        super().__init__(error.message)
        self.error = error
        self.module_name = module_name
        self.path = path


def call_macro_field_function(
    registry: Any,
    call: Any,
    loc: Any,
) -> Any | None:
    """Call a macro-module function from a field default and return the result.

    If the call's resolved_import points to a loaded macro module, looks up
    the function, extracts kwargs, and calls it. Returns None if not resolvable.
    """
    from .diagnostics import SemanticError

    resolved = getattr(call, 'resolved_import', None)
    if resolved is None:
        return None
    mod_name, func_name = resolved
    func = registry.get_export(mod_name, func_name)
    if func is None:
        return None

    if call.args:
        raise SemanticError(
            f"{func_name}() does not accept positional arguments", loc)

    # Unwrap literal kwargs to plain Python values so macro field functions
    # see the same types in both compiler and CPython paths.
    from .parse import (
        TpyStrLiteral, TpyIntLiteral, TpyFloatLiteral, TpyBoolLiteral, TpyNoneLiteral,
    )
    kwargs = {}
    for k, v in call.kwargs.items():
        if isinstance(v, TpyBoolLiteral):
            kwargs[k] = v.value
        elif isinstance(v, (TpyIntLiteral, TpyFloatLiteral, TpyStrLiteral)):
            kwargs[k] = v.value
        elif isinstance(v, TpyNoneLiteral):
            kwargs[k] = None
        else:
            kwargs[k] = v  # non-literal (e.g. TpyName for default_factory)
    # An error the helper raises names it, not the class macro it runs for.
    named = _macro_api._MACRO_NAME.set(func_name)
    try:
        return func(**kwargs)
    except TypeError as e:
        raise SemanticError(f"{func_name}(): {e}", loc) from e
    except _macro_api.MacroError as e:
        raise SemanticError(str(e), e.loc or loc) from e
    finally:
        _macro_api._MACRO_NAME.reset(named)


def validate_and_call_macro(
    macro_fn: Callable,
    cls_info: Any,
    kwargs: dict[str, Any],
    macro_name: str,
    loc: Any,
) -> None:
    """Validate kwargs against macro signature and invoke the macro.

    Inspects the macro function's signature to check for unknown kwargs,
    missing required kwargs, and type mismatches. Wraps errors as
    SemanticError with the decorator's source location.
    """
    # Deferred: sema.registration imports macro_loader, so importing
    # diagnostics at module level would create a circular import.
    from .diagnostics import SemanticError

    sig = inspect.signature(macro_fn)
    params = sig.parameters

    # Skip the first parameter (cls: ClassInfo)
    param_list = list(params.values())
    if not param_list:
        raise SemanticError(
            f"@{macro_name}: macro function must accept a ClassInfo parameter",
            loc,
        )
    _SKIP_KINDS = (inspect.Parameter.VAR_KEYWORD, inspect.Parameter.VAR_POSITIONAL)
    macro_params = {p.name: p for p in param_list[1:] if p.kind not in _SKIP_KINDS}

    # Check for **kwargs -- if present, skip unknown-kwarg validation
    has_var_keyword = any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in param_list[1:]
    )

    # Reject unknown kwargs
    if not has_var_keyword:
        for key in kwargs:
            if key not in macro_params:
                if macro_params:
                    known = "(supported: " + ", ".join(sorted(macro_params)) + ")"
                else:
                    known = "(takes no keyword arguments)"
                raise SemanticError(
                    f"@{macro_name}: unknown keyword argument '{key}' {known}",
                    loc,
                )

    # Check for missing required kwargs (no default value)
    for name, param in macro_params.items():
        if param.default is inspect.Parameter.empty and name not in kwargs:
            raise SemanticError(
                f"@{macro_name}: missing required keyword argument '{name}'",
                loc,
            )

    # Resolve annotations (handles `from __future__ import annotations`
    # which turns annotations into strings at runtime)
    try:
        hints = typing.get_type_hints(macro_fn)
    except Exception:
        hints = {}

    # Type-check values against annotations
    for key, value in kwargs.items():
        if key not in macro_params:
            continue
        ann = hints.get(key)
        if ann is None:
            continue
        if not isinstance(ann, type):
            continue
        if not isinstance(value, ann):
            raise SemanticError(
                f"@{macro_name}: '{key}' must be {ann.__name__}, "
                f"got {type(value).__name__} ({value!r})",
                loc,
            )

    # Call the macro, wrapping unexpected exceptions
    from .macro_api import MacroError

    try:
        with macro_running():
            macro_fn(cls_info, **kwargs)
    except MacroError as e:
        raise SemanticError(str(e), e.loc or loc) from e
    except (SemanticError, FactError):
        raise
    except Exception as e:
        raise SemanticError(
            f"@{macro_name}: macro raised {type(e).__name__}: {e}",
            loc,
        ) from e


_EXTRACTABLE_TYPES = (str, int, float, bool)


def _extract_macro_arg_value(macro_arg: Any, expected_type: type, param_name: str,
                              macro_name: str, loc: Any) -> Any:
    """Extract a Python value from a MacroArg for simple-typed parameters."""
    from .diagnostics import SemanticError
    from .parse import TpyStrLiteral, TpyIntLiteral, TpyFloatLiteral, TpyBoolLiteral

    expr = macro_arg.expr
    _LITERAL_MAP = {
        str: (TpyStrLiteral, "a string literal"),
        int: (TpyIntLiteral, "an integer literal"),
        float: (TpyFloatLiteral, "a float literal"),
        bool: (TpyBoolLiteral, "a boolean literal"),
    }
    literal_type, desc = _LITERAL_MAP[expected_type]
    if not isinstance(expr, literal_type):
        raise SemanticError(
            f"{macro_name}(): '{param_name}' must be {desc}", loc)
    return expr.value


def expand_call_macro(
    macro_fn: Callable,
    ctx: Any,
    macro_args: list,
    macro_kwargs: dict,
    macro_name: str,
    loc: Any,
) -> Any:
    """Validate args and call a call-site macro, returning the replacement
    TpyExpr or MacroBlock.

    Kwargs annotated with simple types (str, int, float, bool) are extracted
    from the MacroArg automatically. Wraps unexpected exceptions as SemanticError.
    """
    # Deferred: sema.registration imports macro_loader
    from .diagnostics import SemanticError
    from .macro_api import MacroError


    # Inspect signature: extract plain values for simple-typed kwargs
    sig = inspect.signature(macro_fn)
    params = list(sig.parameters.values())
    resolved_kwargs: dict[str, Any] = {}
    try:
        hints = typing.get_type_hints(macro_fn)
    except Exception:
        hints = {}
    for key, macro_arg in macro_kwargs.items():
        ann = hints.get(key)
        if isinstance(ann, type) and ann in _EXTRACTABLE_TYPES:
            resolved_kwargs[key] = _extract_macro_arg_value(
                macro_arg, ann, key, macro_name, loc)
        else:
            resolved_kwargs[key] = macro_arg

    try:
        with macro_running():
            result = macro_fn(ctx, *macro_args, **resolved_kwargs)
            if isinstance(result, MacroBlock):
                # Checked again: the macro may have changed its parts.
                result = _macro_api.ast.block(result.stmts, result.result)
    except MacroError as e:
        raise SemanticError(str(e), e.loc or loc) from e
    except SemanticError as e:
        # An error about built syntax (no location of its own) is the
        # call's.
        if e.loc is None:
            e.loc = loc
        raise
    except FactError:
        raise
    except Exception as e:
        raise SemanticError(
            f"{macro_name}(): macro raised {type(e).__name__}: {e}",
            loc,
        ) from e

    if not isinstance(result, (TpyExpr, MacroBlock)):
        kind = type(result)
        got = ("None" if result is None else
               "a statement" if isinstance(result, TpyStmt) else
               f"{'an' if kind.__name__[0] in 'aeiou' else 'a'} "
               f"{kind.__name__}" if kind.__module__ == "builtins" else
               "something else")
        raise SemanticError(
            f"call macro '{macro_name.rpartition('.')[2]}' must return an "
            f"expression or an ast.block, got {got}", loc)
    return result


def _wrap_macro_call(
    fn: Callable, what: str, loc: Any, args: tuple, kwargs: dict,
) -> Any:
    """Invoke a builder-macro Python callable, wrapping unexpected
    exceptions as SemanticError. Mirrors expand_call_macro's pattern.
    """
    from .diagnostics import SemanticError
    from .macro_api import MacroError
    try:
        with macro_running(), builder_running():
            return fn(*args, **kwargs)
    except MacroError as e:
        raise SemanticError(str(e), e.loc or loc) from e
    except (SemanticError, FactError):
        raise
    except Exception as e:
        raise SemanticError(
            f"{what}: macro raised {type(e).__name__}: {e}", loc) from e


def validate_builder_macro(
    macro_cls: type, ctx_obj: Any, args: Any, qname: str, loc: Any,
) -> Any:
    """Instantiate a @builder_macro state class.

    ``macro_cls`` is the user-defined class. ``ctx_obj`` is a
    ``BuilderContext`` (passed positionally to ``__init__``). ``args`` is
    a ``MacroArgs`` value carrying the constructor's positional + kw
    arguments. Returns the constructed state instance.
    """
    return _wrap_macro_call(
        macro_cls, qname, loc, (ctx_obj, args), {})


def expand_builder_method(
    handler: Callable, qname: str, ctx_obj: Any, args: Any, loc: Any,
) -> Any:
    """Invoke a @builder_method / @builder_returns / @builder_terminal
    handler bound to its state instance. Returns the handler's return
    value (None for void steps; child instance for builder_returns;
    TypeInfo for builder_terminal).
    """
    return _wrap_macro_call(
        handler, qname, loc, (ctx_obj, args), {})


class MacroRegistry:
    """Registry of loaded class macros.

    Maps ``(module_name, decorator_name)`` to the Python callable that
    implements the macro.
    """

    def __init__(self, search_dirs: list[Path] | None = None,
                 input_entries: dict[str, dict] | None = None) -> None:
        self._macros: dict[tuple[str, str], Callable] = {}
        self._call_macros: dict[tuple[str, str], Callable] = {}
        self._resolver_macros: dict[tuple[str, str], Callable] = {}
        # Function-level (body) macros: (module, name) -> callable
        self._function_macros: dict[tuple[str, str], Callable] = {}
        # Builder-trace macros: (module, name) -> class object
        self._builder_macros: dict[tuple[str, str], type] = {}
        self._modules: dict[str, Any] = {}
        self._loaded_modules: set[str] = set()
        # module_name -> {dep_module: names_or_None}
        # None means all exports, list means specific names only.
        self._macro_deps: dict[str, dict[str, list[str] | None]] = {}
        # Lib search dirs for resolving macro-to-macro imports
        self._search_dirs: list[Path] = list(search_dirs or [])
        # Guard against circular macro imports
        self._loading: set[str] = set()
        # Build-cache inputs: every loaded macro file, plus the probe
        # outcomes of _resolve_macro_import (paths that must stay absent
        # and existing-but-not-macro files whose content was consulted).
        # input_entries holds each consulted file's read-time manifest
        # entry (see build_cache.capture_input); the Compiler passes its
        # own table so module and macro captures share one dict.
        self.loaded_files: dict[str, str] = {}
        self.probe_missing: list[str] = []
        self.probe_rejected: list[str] = []
        self.input_entries: dict[str, dict] = (
            input_entries if input_entries is not None else {})

    def register(self, module: str, name: str, func: Callable) -> None:
        self._macros[(module, name)] = func

    def get_macro(self, module: str, name: str) -> Callable | None:
        return self._macros.get((module, name))

    def get_call_macro(self, module: str, name: str) -> Callable | None:
        return self._call_macros.get((module, name))

    def get_resolver_macro(self, module: str, name: str) -> Callable | None:
        return self._resolver_macros.get((module, name))

    def defines(self, module: str, name: str) -> bool:
        """Whether macro module `module` registers a macro `name`."""
        return any((module, name) in table for table in (
            self._macros, self._call_macros, self._resolver_macros,
            self._builder_macros))

    def call_site_macro_modules(self) -> set[str]:
        """The macro modules defining a call macro or a resolver macro."""
        return ({m for m, _ in self._call_macros}
                | {m for m, _ in self._resolver_macros})

    def loaded_module_names(self) -> set[str]:
        return set(self._modules)

    def loaded_module(self, name: str) -> Any:
        return self._modules[name]

    def get_function_macro(self, module: str, name: str) -> Callable | None:
        """Look up a @function_macro callable by (module, name)."""
        return self._function_macros.get((module, name))

    def get_builder_macro(self, module: str, name: str) -> type | None:
        """Look up a @builder_macro state class by (module, name)."""
        return self._builder_macros.get((module, name))

    def builder_macro_modules(self) -> set[str]:
        """Module names that have any registered @builder_macro classes."""
        return {mod for mod, _ in self._builder_macros}

    def has_builder_macros(self) -> bool:
        """True if any @builder_macro classes are registered."""
        return bool(self._builder_macros)

    def get_export(self, module: str, name: str) -> Any | None:
        """Look up any exported name from a loaded macro module."""
        mod = self._modules.get(module)
        if mod is None:
            return None
        return getattr(mod, name, None)

    def get_deps(self, module_name: str) -> dict[str, list[str] | None]:
        """Return MACRO_DEPS for a loaded macro module.

        Returns dict mapping dep module name to list of specific names (or None
        for all exports). Empty dict if no deps declared.
        """
        return self._macro_deps.get(module_name, {})

    def _resolve_macro_import(self, name: str) -> Any | None:
        """Resolve an import to another macro module from lib search paths.

        Returns the loaded module object, or None if not found.
        """
        if name in self._modules:
            return self._modules[name]
        if name in self._loading:
            raise ImportError(f"Circular macro module import: '{name}'")
        for d in self._search_dirs:
            path = d / Path(name.replace(".", "/")).with_suffix(".py")
            if path.is_file():
                capture_input(self.input_entries, path)  # before the read
                source = path.read_text()
                try:
                    kind = read_source_settings(source)[1].kind
                except ParseError as e:
                    raise MacroImportSettingsError(e, name, path) from e
                if kind == "macro":
                    self.load_module(name, path)
                    return self._modules.get(name)
                self.probe_rejected.append(str(path))
            else:
                self.probe_missing.append(str(path))
        return None

    def set_search_dirs(self, search_dirs: list[Path]) -> None:
        self._search_dirs = list(search_dirs)

    def is_loaded(self, module_name: str) -> bool:
        return module_name in self._loaded_modules

    def load_module(self, module_name: str, file_path: Path) -> None:
        """Load a macro module via CPython and register its exports.

        Functions decorated with ``@class_macro`` are registered automatically.
        """
        if module_name in self._loaded_modules:
            return
        self.loaded_files[module_name] = str(file_path)
        capture_input(self.input_entries, file_path)  # before exec's read

        # Ensure tpyc is importable (macro modules import from tpyc.macro_api)
        tpyc_parent = str(Path(__file__).resolve().parent.parent)
        if tpyc_parent not in sys.path:
            sys.path.insert(0, tpyc_parent)

        spec = importlib.util.spec_from_file_location(
            f"_tpy_macro_{module_name}", str(file_path)
        )
        if spec is None or spec.loader is None:
            raise RuntimeError(
                f"Cannot load macro module '{module_name}' from {file_path}"
            )

        mod = importlib.util.module_from_spec(spec)
        mod.__builtins__ = _make_restricted_builtins(module_name, self)
        self._loading.add(module_name)
        outer = _macro_api._loading_for_compiler
        _macro_api._loading_for_compiler = True
        # A node the module builds takes no attribute of its own either.
        named = _macro_api._MACRO_NAME.set(module_name)
        try:
            spec.loader.exec_module(mod)
        except MacroImportSettingsError:
            _macro_api._pending_macro_deps = None
            raise
        except Exception as e:
            _macro_api._pending_macro_deps = None
            raise RuntimeError(
                f"Error executing macro module '{module_name}' ({file_path}): {e}"
            ) from e
        finally:
            _macro_api._MACRO_NAME.reset(named)
            _macro_api._loading_for_compiler = outer
            self._loading.discard(module_name)

        self._modules[module_name] = mod

        # Read deps registered via macro_deps() during module execution
        if _macro_api._pending_macro_deps is not None:
            self._macro_deps[module_name] = _macro_api._pending_macro_deps
            _macro_api._pending_macro_deps = None

        # Scan for @class_macro and @call_macro decorated functions, and
        # @builder_macro decorated classes.
        for attr_name in dir(mod):
            obj = getattr(mod, attr_name)
            if isinstance(obj, type) and getattr(obj, '_is_builder_macro', False):
                self._builder_macros[(module_name, attr_name)] = obj
                continue
            if callable(obj):
                if getattr(obj, '_is_class_macro', False):
                    self.register(module_name, attr_name, obj)
                if getattr(obj, '_is_call_macro', False):
                    self._call_macros[(module_name, attr_name)] = obj
                if getattr(obj, '_is_resolver_macro', False):
                    self._resolver_macros[(module_name, attr_name)] = obj
                if getattr(obj, '_is_function_macro', False):
                    self._function_macros[(module_name, attr_name)] = obj

        self._loaded_modules.add(module_name)
