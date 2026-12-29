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
    "run_bindings": "ast", "module_run": "ast", "outer_names": "ast", "placement": "sema",
    "storage_trace": "sema", "macro_loader": "sema",
    "macro_state": "shared",
    "frontend_plugin": "frontend",
    "backend": "driver", "compiler": "driver", "cli": "driver", "repl": "driver",
    "repl_backends": "driver", "source_comments": "driver",
    "build_cache": "driver", "_build_hook": "driver",
    "explain": "driver", "inspect_record": "driver", "inspect_tree": "driver",
    "dump_types": "driver", "install_docs": "driver",
    "layers": "shared",
    "__main__": "driver", "__init__": "shared",
}

# The packages under `packages/` and which of them, or of `tpyc`, each may
# import; `tpyc` any part of it, and through one folder of the package only.
# `tpyc` itself reaches them through one module only.
PACKAGES: dict[str, tuple[str, ...]] = {
    "tpy_thir": (),
    "tpy_mir": ("tpy_thir",),
    "tpy_lower": ("tpy_thir", "tpyc"),
    "tpy_analyze": ("tpy_thir", "tpy_mir"),
    "tpy_cpp": ("tpy_thir", "tpy_mir"),
}
COMPILER_READERS = {"tpy_lower": "sema"}
# The folders of a package, each of which may import itself and those before it.
FOLDERS = {
    "tpy_thir": ("model", "queries", "text", "check"),
    "tpy_mir": ("model", "text"),
}
PACKAGE_USER = "backend"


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
