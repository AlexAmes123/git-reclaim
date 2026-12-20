from __future__ import annotations

import hashlib
from typing import Optional

from tree_sitter import Language, Node, Parser

from .languages import LanguageSpec
from .models import Symbol

_PARSERS: dict[str, Parser] = {}
_MAX_SIGNATURE_LEN = 240


def _get_parser(spec: LanguageSpec) -> Parser:
    parser = _PARSERS.get(spec.name)
    if parser is None:
        parser = Parser(Language(spec.loader()))
        _PARSERS[spec.name] = parser
    return parser


def normalize_body_hash(body: str) -> str:
    normalized = "\n".join(
        line.strip() for line in body.splitlines() if line.strip()
    )
    return hashlib.sha256(normalized.encode("utf-8", errors="replace")).hexdigest()


def _node_text(node: Node, source: bytes) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _extract_signature(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:_MAX_SIGNATURE_LEN]
    return ""


def _make_symbol(
    kind: str,
    name: str,
    container: Optional[str],
    span_node: Node,
    sig_node: Node,
    source: bytes,
) -> Symbol:
    body = _node_text(span_node, source)
    sig = _extract_signature(_node_text(sig_node, source))
    qualified = f"{container}.{name}" if container else name
    return Symbol(
        kind=kind,
        name=name,
        qualified_name=qualified,
        signature=sig,
        body=body,
        body_hash=normalize_body_hash(body),
        start_line=span_node.start_point[0] + 1,
        end_line=span_node.end_point[0] + 1,
    )


def _name_from_field(node: Node, source: bytes, field: str = "name") -> Optional[str]:
    child = node.child_by_field_name(field)
    if child is None:
        return None
    text = _node_text(child, source).strip()
    return text or None


def _extract_python(node: Node, source: bytes, container: Optional[str], out: list[Symbol]) -> None:
    if node.type == "decorated_definition":
        inner = node.child_by_field_name("definition")
        if inner is not None:
            _handle_python_def(inner, node, source, container, out)
        return

    if node.type in ("class_definition", "function_definition"):
        _handle_python_def(node, node, source, container, out)
        return

    for child in node.children:
        _extract_python(child, source, container, out)


def _handle_python_def(
    def_node: Node,
    span_node: Node,
    source: bytes,
    container: Optional[str],
    out: list[Symbol],
) -> None:
    name = _name_from_field(def_node, source)
    if not name:
        return
    if def_node.type == "class_definition":
        out.append(_make_symbol("class", name, container, span_node, def_node, source))
        body = def_node.child_by_field_name("body")
        if body is not None:
            next_container = f"{container}.{name}" if container else name
            for child in body.children:
                _extract_python(child, source, next_container, out)
    elif def_node.type == "function_definition":
        kind = "method" if container else "function"
        out.append(_make_symbol(kind, name, container, span_node, def_node, source))


def _enclosing_var_decl(var_declarator: Node) -> Node:
    parent = var_declarator.parent
    if parent is not None and parent.type in ("lexical_declaration", "variable_declaration"):
        return parent
    return var_declarator


def _extract_js_ts(node: Node, source: bytes, container: Optional[str], out: list[Symbol]) -> None:
    ntype = node.type

    if ntype == "function_declaration":
        name = _name_from_field(node, source)
        if name:
            out.append(_make_symbol("function", name, container, node, node, source))
        return

    if ntype == "class_declaration":
        name = _name_from_field(node, source)
        if name:
            out.append(_make_symbol("class", name, container, node, node, source))
            body = node.child_by_field_name("body")
            if body is not None:
                next_container = f"{container}.{name}" if container else name
                for child in body.children:
                    _extract_js_ts(child, source, next_container, out)
        return

    if ntype == "method_definition":
        name = _name_from_field(node, source)
        if name:
            out.append(_make_symbol("method", name, container, node, node, source))
        return

    if ntype == "variable_declarator":
        value = node.child_by_field_name("value")
        name = _name_from_field(node, source)
        if name and value is not None and value.type in ("arrow_function", "function_expression"):
            span = _enclosing_var_decl(node)
            out.append(_make_symbol("function", name, container, span, span, source))
        return

    if ntype in ("interface_declaration", "type_alias_declaration"):
        name = _name_from_field(node, source)
        if name:
            out.append(_make_symbol("type", name, container, node, node, source))
        return

    for child in node.children:
        _extract_js_ts(child, source, container, out)


def _go_receiver_type(method_node: Node, source: bytes) -> Optional[str]:
    receiver = method_node.child_by_field_name("receiver")
    if receiver is None:
        return None
    for child in receiver.named_children:
        if child.type == "parameter_declaration":
            type_node = child.child_by_field_name("type")
            if type_node is not None:
                return _node_text(type_node, source).strip().lstrip("*")
    return None


def _extract_go(node: Node, source: bytes, out: list[Symbol]) -> None:
    ntype = node.type

    if ntype == "function_declaration":
        name = _name_from_field(node, source)
        if name:
            out.append(_make_symbol("function", name, None, node, node, source))
        return

    if ntype == "method_declaration":
        name = _name_from_field(node, source)
        if name:
            receiver_type = _go_receiver_type(node, source)
            out.append(_make_symbol("method", name, receiver_type, node, node, source))
        return

    if ntype == "type_spec":
        name = _name_from_field(node, source)
        if name:
            span = node.parent if node.parent is not None and node.parent.type == "type_declaration" else node
            out.append(_make_symbol("type", name, None, span, node, source))
        return

    for child in node.children:
        _extract_go(child, source, out)


def _extract_rust(node: Node, source: bytes, container: Optional[str], out: list[Symbol]) -> None:
    ntype = node.type

    if ntype in ("function_item", "function_signature_item"):
        name = _name_from_field(node, source)
        if name:
            kind = "method" if container else "function"
            out.append(_make_symbol(kind, name, container, node, node, source))
        return

    if ntype == "impl_item":
        impl_type = _name_from_field(node, source, field="type")
        body = node.child_by_field_name("body")
        if body is not None:
            for child in body.children:
                _extract_rust(child, source, impl_type, out)
        return

    if ntype in ("struct_item", "enum_item"):
        name = _name_from_field(node, source)
        if name:
            out.append(_make_symbol("type", name, container, node, node, source))
        return

    if ntype == "trait_item":
        name = _name_from_field(node, source)
        if name:
            out.append(_make_symbol("type", name, container, node, node, source))
            body = node.child_by_field_name("body")
            if body is not None:
                for child in body.children:
                    _extract_rust(child, source, name, out)
        return

    for child in node.children:
        _extract_rust(child, source, container, out)


def _csharp_signature(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("["):
            return stripped[:_MAX_SIGNATURE_LEN]
    return _extract_signature(text)


def _make_csharp_symbol(
    kind: str,
    name: str,
    container: Optional[str],
    node: Node,
    source: bytes,
) -> Symbol:
    body = _node_text(node, source)
    sig = _csharp_signature(body)
    qualified = f"{container}.{name}" if container else name
    return Symbol(
        kind=kind,
        name=name,
        qualified_name=qualified,
        signature=sig,
        body=body,
        body_hash=normalize_body_hash(body),
        start_line=node.start_point[0] + 1,
        end_line=node.end_point[0] + 1,
    )


def _extract_csharp(node: Node, source: bytes, container: Optional[str], out: list[Symbol]) -> None:
    ntype = node.type

    if ntype == "class_declaration":
        name = _name_from_field(node, source)
        if name:
            out.append(_make_csharp_symbol("class", name, container, node, source))
            body = node.child_by_field_name("body")
            if body is not None:
                next_container = f"{container}.{name}" if container else name
                for child in body.children:
                    _extract_csharp(child, source, next_container, out)
        return

    if ntype in ("struct_declaration", "record_declaration", "interface_declaration"):
        name = _name_from_field(node, source)
        if name:
            out.append(_make_csharp_symbol("type", name, container, node, source))
            body = node.child_by_field_name("body")
            if body is not None:
                next_container = f"{container}.{name}" if container else name
                for child in body.children:
                    _extract_csharp(child, source, next_container, out)
        return

    if ntype in ("enum_declaration", "delegate_declaration"):
        name = _name_from_field(node, source)
        if name:
            out.append(_make_csharp_symbol("type", name, container, node, source))
        return

    if ntype == "method_declaration":
        name = _name_from_field(node, source)
        if name:
            kind = "method" if container else "function"
            out.append(_make_csharp_symbol(kind, name, container, node, source))
        return

    if ntype == "constructor_declaration":
        name = _name_from_field(node, source)
        if name:
            out.append(_make_csharp_symbol("method", name, container, node, source))
        return

    if ntype == "local_function_statement" and container is None:
        name = _name_from_field(node, source)
        if name:
            out.append(_make_csharp_symbol("function", name, None, node, source))
        return

    for child in node.children:
        _extract_csharp(child, source, container, out)


def extract_symbols(source_bytes: bytes, spec: LanguageSpec) -> list[Symbol]:
    if not source_bytes:
        return []
    parser = _get_parser(spec)
    tree = parser.parse(source_bytes)
    root = tree.root_node
    out: list[Symbol] = []
    if spec.name == "python":
        _extract_python(root, source_bytes, None, out)
    elif spec.name in ("javascript", "typescript", "tsx"):
        _extract_js_ts(root, source_bytes, None, out)
    elif spec.name == "go":
        _extract_go(root, source_bytes, out)
    elif spec.name == "rust":
        _extract_rust(root, source_bytes, None, out)
    elif spec.name == "csharp":
        _extract_csharp(root, source_bytes, None, out)
    return out
