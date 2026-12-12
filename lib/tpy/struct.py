"""struct module as compile-time macros.

Parses format string literals at compile time and expands to typed
reads via tpy.unsafe.unsafe_read_* functions.

Supported functions: unpack_from, unpack, calcsize.
Supported format codes: b, B, h, H, i, I, q, Q, f, d, ?, Ns, x.
Supported byte orders: < (little-endian), > ! (big-endian), = @ (native).
Format string must be a literal (compile-time expansion).

TODO: pack, pack_into (need statement expression or buffer-builder pattern).
TODO: e (float16), P (pointer), n/N (ssize_t/size_t).
"""
__tpy__ = {"mod": "macro"}

from tpyc.macro_api import (
    CallMacroContext, MacroArg, MacroError,
    call_macro, macro_deps, ast, types, Expr,
    TpyStrLiteral, TpyIntLiteral,
)

macro_deps("tpy.unsafe")

# Format code -> (byte_size, read_function_name)
_FORMAT_CODES: dict[str, tuple[int, str]] = {
    'b': (1, 'unsafe_read_i8'),
    'B': (1, 'unsafe_read_u8'),
    'h': (2, 'unsafe_read_i16'),
    'H': (2, 'unsafe_read_u16'),
    'i': (4, 'unsafe_read_i32'),
    'I': (4, 'unsafe_read_u32'),
    'q': (8, 'unsafe_read_i64'),
    'Q': (8, 'unsafe_read_u64'),
    'f': (4, 'unsafe_read_f32'),
    'd': (8, 'unsafe_read_f64'),
    '?': (1, 'unsafe_read_u8'),  # bool: read as u8, wrap in bool()
}


def _parse_format(fmt: str) -> tuple[str, list[tuple[str, int, bool]]]:
    """Parse a struct format string.

    Returns (byte_order, fields) where fields is a list of
    (read_func_name, byte_size, is_bool) tuples.
    For 'Ns' format, returns ('unsafe_read_bytes', N, False).
    """
    if not fmt:
        raise MacroError("Empty format string")

    # Parse byte order prefix
    byte_order = '<'  # default: little-endian
    i = 0
    if fmt[0] in '<>!=@':
        byte_order = fmt[0]
        i = 1

    fields: list[tuple[str, int, bool]] = []
    while i < len(fmt):
        # Check for count prefix (e.g. '8s', '3B')
        count = 0
        while i < len(fmt) and fmt[i].isdigit():
            count = count * 10 + int(fmt[i])
            i += 1

        if i >= len(fmt):
            raise MacroError(f"Incomplete format string: '{fmt}'")

        code = fmt[i]
        i += 1

        if code == 's':
            if count == 0:
                raise MacroError("'s' format requires a count prefix (e.g. '8s')")
            fields.append(('unsafe_read_bytes', count, False))
        elif code in _FORMAT_CODES:
            byte_size, func_name = _FORMAT_CODES[code]
            is_bool = (code == '?')
            repeat = count if count > 0 else 1
            for _ in range(repeat):
                fields.append((func_name, byte_size, is_bool))
        elif code == 'x':
            # Padding byte -- skip
            repeat = count if count > 0 else 1
            fields.append(('__pad__', repeat, False))
        else:
            raise MacroError(f"Unsupported struct format code: '{code}'")

    return byte_order, fields


def _needs_bswap(byte_order: str) -> bool:
    """Check if byte order requires byte swapping (big-endian on LE host)."""
    return byte_order in ('>', '!')


_READ_TYPES: dict[str, str] = {
    'unsafe_read_i8': 'int8', 'unsafe_read_u8': 'uint8',
    'unsafe_read_i16': 'int16', 'unsafe_read_u16': 'uint16',
    'unsafe_read_i32': 'int32', 'unsafe_read_u32': 'uint32',
    'unsafe_read_i64': 'int64', 'unsafe_read_u64': 'uint64',
    'unsafe_read_f32': 'float32', 'unsafe_read_f64': 'float',
    'unsafe_read_bytes': 'bytes',
}


def _type(name: str):
    t = getattr(type(types), name)
    return t.fget(types) if isinstance(t, property) else t(types)


def _helper_key(byte_order: str, fields: list[tuple[str, int, bool]]) -> str:
    """One key per parsed layout, so `<BB` and `<2B` share a helper."""
    order = {"<": "le", "=": "ne", "@": "na"}.get(byte_order, "be")
    parts = [order] + [f"{name.removeprefix('unsafe_read_')}{size}{'b' if b else ''}"
                       for name, size, b in fields]
    return "_".join(p.replace("__pad__", "x") for p in parts)


def _unpack(ctx: CallMacroContext, op: str, fmt_arg: MacroArg,
            data_arg: MacroArg, offset_arg: MacroArg | None) -> Expr:
    """The call of a helper emitted once per (operation, offset mode,
    format): the data and a run-time offset are each evaluated once, as
    CPython evaluates them."""
    if not isinstance(fmt_arg.expr, TpyStrLiteral):
        raise MacroError(f"struct.{op}: format string must be a string literal")
    fmt = fmt_arg.expr.value
    byte_order, fields = _parse_format(fmt)
    if _needs_bswap(byte_order):
        raise MacroError(f"struct.{op}: big-endian byte order not yet implemented")
    offset = offset_arg.expr if offset_arg is not None else None
    if offset is None:
        mode, base = "none", 0
    elif isinstance(offset, TpyIntLiteral):
        mode, base = f"at{offset.value}", offset.value
    else:
        mode, base = "rt", None
    elements: list[Expr] = []
    elem_types = []
    byte_pos = 0
    data = ast.fresh_tmp("data")
    off = ast.fresh_tmp("offset")
    for func_name, size, is_bool in fields:
        if func_name == '__pad__':
            byte_pos += size
            continue
        if base is not None:
            off_expr = ast.int_lit(base + byte_pos)
        elif byte_pos == 0:
            off_expr = ast.name(off)
        else:
            off_expr = ast.binop(ast.name(off), "+", ast.int_lit(byte_pos))
        unsafe = ctx.module("tpy.unsafe")
        if func_name == 'unsafe_read_bytes':
            call: Expr = ast.method_call(unsafe, func_name,
                                         [ast.name(data), off_expr, ast.int_lit(size)])
        else:
            call = ast.method_call(unsafe, func_name, [ast.name(data), off_expr])
        if is_bool:
            call = ast.call(ctx.builtin("bool"), [ast.binop(call, "!=", ast.int_lit(0))])
            elem_types.append(_type("bool"))
        else:
            elem_types.append(_type(_READ_TYPES[func_name]))
        elements.append(call)
        byte_pos += size
    if not elements:
        raise MacroError(f"struct.{op}: format string has no data fields")
    params = [(data, _type("bytes"))]
    args = [data_arg.expr]
    if base is None:
        params.append((off, _type("int32")))
        args.append(offset)
        if offset_arg.position < data_arg.position:
            # `unpack_from(fmt, offset=o(), buffer=b())`: the helper takes
            # its operands in the order the call evaluates them.
            params.reverse()
            args.reverse()
            mode += "_ob"
    name = ctx.emit_function(
        f"struct_{op}_{mode}_{_helper_key(byte_order, fields)}", params,
        types.tuple(elem_types), [ast.return_(ast.tuple_lit(elements))])
    return ast.call(name, args)


@call_macro
def unpack_from(
    ctx: CallMacroContext,
    format: MacroArg,
    /,
    buffer: MacroArg,
    offset: MacroArg | None = None,
) -> Expr:
    """Expand struct.unpack_from('<hh', data, offset) to a helper call
    (CPython's parameters: `unpack_from(format, /, buffer, offset=0)`)."""
    return _unpack(ctx, "unpack_from", format, buffer, offset)


@call_macro
def unpack(
    ctx: CallMacroContext,
    format: MacroArg,
    buffer: MacroArg,
    /,
) -> Expr:
    """Expand struct.unpack('<hh', data) to a helper call (CPython's
    parameters: `unpack(format, buffer, /)`)."""
    return _unpack(ctx, "unpack", format, buffer, None)


@call_macro
def calcsize(
    ctx: CallMacroContext,
    format: MacroArg,
    /,
) -> Expr:
    """Expand struct.calcsize('<hh') to a compile-time integer literal."""
    if not isinstance(format.expr, TpyStrLiteral):
        raise MacroError(
            "struct.calcsize: format string must be a string literal")

    fmt = format.expr.value
    _, fields = _parse_format(fmt)

    total = 0
    for _, size, _ in fields:
        total += size

    return ast.int_lit(total)
