"""The C++ spelling of a Python identifier: a name that is a C++ keyword
or built-in type name takes a trailing underscore. Template parameters
are compiler-owned names (`type_param_cpp_name` and the generated
`T_<p>` / `F_<p>` deduced-argument names)."""

from __future__ import annotations

from typing import Iterable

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


def type_param_cpp_args(names: Iterable[str]) -> list[str]:
    """The C++ template arguments naming the source type parameters
    `names` (`Box<__tpy_tp_T>`)."""
    return [type_param_cpp_name(n) for n in names]


def protocol_param_template_name(pname: str) -> str:
    """Deduced template-argument name for a static-protocol param.

    Shared `T_<pname>` spelling for every site that must agree on one name:
    the template headers (`emit_signature.template_head`,
    `frame_template_parts`), the parameter declaration, the captured-param
    frame field (`emit_signature`'s FRAME_FIELD), and a for-loop over the param
    (`_analyze_for_strategy`). The raw (unescaped) `pname` is used
    deliberately so all three agree even when `pname` is a C++ keyword --
    escaping here would diverge from the declaration.
    """
    return f"T_{pname}"


def fn_param_template_name(pname: str) -> str:
    """Deduced template-argument name for an `Fn` (callable) param in a
    resumable coro/generator frame. Sibling of `protocol_param_template_name`:
    same raw-`pname` discipline so the template-header declaration, the frame
    field, and the struct instantiation all agree even for C++-keyword names.
    Distinct `F_` prefix avoids colliding with a protocol param's `T_<pname>`.
    """
    return f"F_{pname}"


def incoming_param_name(name: str) -> str:
    """The C++ name a signature gives the incoming storage of parameter
    `name` where the body rebinds it: the body's owned copy takes the
    parameter's own name."""
    return f"__param_{escape_cpp_name(name)}"
