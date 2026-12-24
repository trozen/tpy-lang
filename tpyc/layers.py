"""The compiler's import layers: which layer each `tpyc` module belongs to
and the order between them (shared < ast < frontend < sema / interop <
interop emit < driver)."""

from __future__ import annotations

RANK = {
    "shared": 0, "ast": 0.5, "frontend": 1, "sema": 2, "interop": 2,
    "interop_emit": 5, "driver": 6,
}
SOFT = {("interop_emit", "sema")}
TOP = {
    "typesys": "shared", "type_def_registry": "shared", "identity_map": "shared",
    "diagnostics": "shared", "qnames": "shared", "module_names": "shared",
    "namespace": "shared", "scc": "shared", "cycle_detection": "shared",
    "toolchain": "shared", "cpp_template": "shared", "facts": "shared",
    "cpp_names": "shared", "codegen_error": "shared",
    "compilation_context": "shared", "frontend_diagnostics": "shared",
    "holders": "shared", "symbol_binding": "shared",
    "frame_capture": "shared",
    "coercions": "sema", "emitted_members": "sema", "header_members": "sema",
    "macro_api": "sema",
    "import_order": "driver",
    "value_category": "sema", "prescan": "sema", "liveness": "sema",
    "run_bindings": "ast", "placement": "sema",
    "storage_trace": "sema", "macro_loader": "sema",
    "macro_state": "shared",
    "frontend_plugin": "frontend",
    "backend": "driver", "compiler": "driver", "cli": "driver", "repl": "driver",
    "repl_backends": "driver", "build_cache": "driver", "_build_hook": "driver",
    "explain": "driver", "dump_types": "driver", "install_docs": "driver",
    "layers": "shared",
    "__main__": "driver", "__init__": "shared",
}


def layer_of(rel: str) -> str:
    parts = rel.split("/")
    head = parts[0]
    if rel in ("parse", "parse/nodes"):
        return "ast"
    if head in ("parse", "frontend_ir"):
        return "frontend"
    if head == "sema":
        return "sema"
    if rel == "interop/extension":
        return "interop_emit"
    if rel == "interop/module_validators":
        return "driver"
    if head == "interop":
        return "interop"
    if head == "modules":
        return "shared"
    if head == "build":
        return "driver"
    return TOP.get(head, "UNCLASSIFIED")


def layer_of_module(module: str) -> str:
    """`layer_of` for a dotted module name (`tpyc.sema.record_traits`);
    UNCLASSIFIED outside the tpyc package."""
    if module != "tpyc" and not module.startswith("tpyc."):
        return "UNCLASSIFIED"
    rel = module.removeprefix("tpyc.").replace(".", "/")
    return layer_of("__init__" if module == "tpyc" else rel.removesuffix("/__init__"))
