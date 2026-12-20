# Adding a language

Follow these four steps to add support for a new Tree-sitter language grammar.

## 1. Add the grammar dependency

Check PyPI for a wheel compatible with Python 3.9 and `tree-sitter>=0.23.0,<0.25`. Add the package to `dependencies` in `pyproject.toml`:

```toml
"tree-sitter-java>=0.23.0,<0.25",
```

Install the updated dependency into your local virtual environment:

```bash
.venv/bin/pip install "tree-sitter-java>=0.23.0,<0.25"
```

## 2. Register a `LanguageSpec`

Import the grammar module in `src/git_reclaim/languages.py` and append a `LanguageSpec` entry to `LANGUAGE_SPECS`:

```python
import tree_sitter_java

LanguageSpec(
    name="java",
    extensions=(".java",),
    comment_prefix="//",
    loader=tree_sitter_java.language,
),
```

`spec_for_path` and `spec_for_name` read from `LANGUAGE_SPECS`, so CLI filtering and provenance headers pick up the new language automatically.

## 3. Add an AST walker

Write a walker function in `src/git_reclaim/ast_extract.py` that visits the grammar's definition nodes and appends `Symbol` records using `_make_symbol`.

```python
def _extract_java(
    node: Node,
    source: bytes,
    container: Optional[str],
    out: list[Symbol],
) -> None:
    if node.type == "class_declaration":
        name = _name_from_field(node, source)
        if name:
            out.append(_make_symbol("class", name, container, node, node, source))
            body = node.child_by_field_name("body")
            if body is not None:
                next_container = f"{container}.{name}" if container else name
                for child in body.children:
                    _extract_java(child, source, next_container, out)
        return
    if node.type == "method_declaration":
        name = _name_from_field(node, source)
        if name:
            out.append(_make_symbol("method", name, container, node, node, source))
        return
    for child in node.children:
        _extract_java(child, source, container, out)
```

Dispatch to `_extract_java` from `extract_symbols`.

## 4. Add unit tests and update the web dropdown

1. Add a test method in `tests/test_ast_extract.py` covering classes, methods, functions, and types for the new language.
2. Add an `<option value="java">java</option>` entry to the `#lang` select element in `src/git_reclaim/web.py`.
3. Update the supported languages table in `README.md`.
4. Run `.venv/bin/python -m unittest discover -s tests -v`.
