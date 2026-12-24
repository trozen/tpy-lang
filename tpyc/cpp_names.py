"""The C++ spelling of a Python identifier: a name that is a C++ keyword
or built-in type name takes a trailing underscore. Template parameters
are compiler-owned names (`type_param_cpp_name`). A module's name takes its C++
namespace (`module_to_cpp_namespace`), which a reference from another
module spells in full (`qualified_cpp_name`)."""

from __future__ import annotations

from .compilation_context import get_current_compiler

# C++ reserved keywords and common type names that conflict with Python identifiers.
# When a Python name matches one of these, codegen appends '_' to avoid C++ errors.
CPP_RESERVED_WORDS: frozenset[str] = frozenset({
    # C++ keywords
    "alignas", "alignof", "and", "and_eq", "asm", "auto", "bitand", "bitor",
    "bool", "break", "case", "catch", "char", "char8_t", "char16_t", "char32_t",
    "class", "compl", "concept", "const", "consteval", "constexpr", "constinit",
    "const_cast", "continue", "co_await", "co_return", "co_yield",
    "decltype", "default", "delete", "do", "double", "dynamic_cast",
    "else", "enum", "explicit", "export", "extern",
    "false", "float", "for", "friend", "goto",
    "if", "inline", "int", "long", "mutable",
    "namespace", "new", "noexcept", "not", "not_eq", "nullptr",
    "operator", "or", "or_eq",
    "private", "protected", "public",
    "register", "reinterpret_cast", "requires", "return",
    "short", "signed", "sizeof", "static", "static_assert", "static_cast",
    "struct", "switch",
    "template", "this", "thread_local", "throw", "true", "try", "typedef",
    "typeid", "typename",
    "union", "unsigned", "using",
    "virtual", "void", "volatile",
    "wchar_t", "while",
    "xor", "xor_eq",
})


def escape_cpp_name(name: str) -> str:
    """Escape a Python identifier that clashes with a C++ reserved word.

    Appends '_' to names that collide with C++ keywords or built-in type names.
    Leaves other names unchanged.  Dunder names (__x__) and internal names
    (starting with __tpy) are never escaped -- they are compiler-generated.
    """
    if name in CPP_RESERVED_WORDS:
        return name + "_"
    return name


def type_param_cpp_name(name: str) -> str:
    """THE C++ name of a source type parameter `name`, at its declaration
    and at every reference. In the compiler's reserved `__tpy_` prefix, so
    it meets no C++ keyword or typedef, no name the printer invents
    (`S_INITIAL`, `waker`, `F_<x>`) and no base template's member; a user
    name spelled with the prefix still can
    (BUGS.md#user-name-in-type-param-cpp-namespace)."""
    return f"__tpy_tp_{name}"


def module_to_cpp_namespace(module_name: str) -> str:
    """Convert a dotted module name to a C++ namespace.

    Checks the namespace map first (for `__tpy__` "cpp_namespace" overrides),
    falls back to "tpyapp::{module_name}".
    """
    compiler = get_current_compiler()
    if compiler is not None and module_name in compiler.namespace_map:
        return compiler.namespace_map[module_name]
    return default_module_namespace(module_name)


def cpp_module_path(module_name: str) -> str:
    """A dotted module name (or a relative part of one) as a C++
    namespace path. A part that is a C++ keyword or already ends in `_`
    gains a `_`, which keeps the encoding one-to-one: `new` -> `new_`,
    `new_` -> `new__`."""
    return "::".join(
        part + "_" if part in CPP_RESERVED_WORDS or part.endswith("_")
        else part
        for part in module_name.split("."))


def default_module_namespace(module_name: str) -> str:
    """The C++ namespace of a module without a `cpp_namespace` setting."""
    return f"tpyapp::{cpp_module_path(module_name)}"


def qualified_cpp_name(module_name: str, name: str) -> str:
    """Build an absolute-qualified C++ name for cross-module references.

    Example: ("shapes", "Circle") -> "::tpyapp::shapes::Circle"
    Example: ("shapes", "Container.Inner") -> "::tpyapp::shapes::Container::Inner"
    """
    cpp_name = "::".join(escape_cpp_name(part) for part in name.split("."))
    return f"::{module_to_cpp_namespace(module_name)}::{cpp_name}"


def qualify_native_name(name: str) -> str:
    """Force @native call-site emission to absolute global scope.

    Any non-empty name gets a leading `::` so C++ unqualified lookup can't
    bind it to a member function, enclosing-namespace symbol, or ADL hit
    before finding the intended native symbol. Idempotent: names that
    already start with `::` are left alone.

    Example: "socket" -> "::socket", "tpy::__len__" -> "::tpy::__len__",
    "::already_global" -> "::already_global".
    """
    if not name or name.startswith("::"):
        return name
    return f"::{name}"


def get_include_path(module_name: str) -> str | None:
    """Get the include path override for a module, or None for default.

    Returns None when no compilation is active (matches the previous
    empty-default-dict behavior for callers like BuildLayout's pure
    path-shape tests).
    """
    compiler = get_current_compiler()
    if compiler is None:
        return None
    return compiler.include_path_map.get(module_name)


def module_to_include_path(module_name: str) -> str:
    """Resolve include path for a module: override if set, else default from name."""
    override = get_include_path(module_name)
    if override is not None:
        return override
    parts = module_name.split('.')
    if len(parts) == 1:
        return f"{parts[0]}.hpp"
    return '/'.join(parts[:-1]) + f"/{parts[-1]}.hpp"


# A native module's init lives in a namespace TPy owns rather than the
# binding's `cpp_namespace`, which is the user's (and may be shared by
# several native modules).
NATIVE_INIT_NAMESPACE = "tpynative"
