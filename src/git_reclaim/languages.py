from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Callable, Optional

import tree_sitter_c_sharp
import tree_sitter_go
import tree_sitter_javascript
import tree_sitter_python
import tree_sitter_rust
import tree_sitter_typescript


@dataclass(frozen=True)
class LanguageSpec:
    name: str
    extensions: tuple[str, ...]
    comment_prefix: str
    loader: Callable[[], object]


LANGUAGE_SPECS: tuple[LanguageSpec, ...] = (
    LanguageSpec(
        name="python",
        extensions=(".py",),
        comment_prefix="#",
        loader=tree_sitter_python.language,
    ),
    LanguageSpec(
        name="javascript",
        extensions=(".js", ".mjs", ".cjs", ".jsx"),
        comment_prefix="//",
        loader=tree_sitter_javascript.language,
    ),
    LanguageSpec(
        name="typescript",
        extensions=(".ts", ".mts", ".cts"),
        comment_prefix="//",
        loader=tree_sitter_typescript.language_typescript,
    ),
    LanguageSpec(
        name="tsx",
        extensions=(".tsx",),
        comment_prefix="//",
        loader=tree_sitter_typescript.language_tsx,
    ),
    LanguageSpec(
        name="go",
        extensions=(".go",),
        comment_prefix="//",
        loader=tree_sitter_go.language,
    ),
    LanguageSpec(
        name="rust",
        extensions=(".rs",),
        comment_prefix="//",
        loader=tree_sitter_rust.language,
    ),
    LanguageSpec(
        name="csharp",
        extensions=(".cs",),
        comment_prefix="//",
        loader=tree_sitter_c_sharp.language,
    ),
)

_LANGUAGE_ALIASES: dict[str, str] = {
    "c#": "csharp",
    "cs": "csharp",
    "c-sharp": "csharp",
}

_EXT_TO_SPEC: dict[str, LanguageSpec] = {
    ext: spec for spec in LANGUAGE_SPECS for ext in spec.extensions
}

_NAME_TO_SPEC: dict[str, LanguageSpec] = {spec.name: spec for spec in LANGUAGE_SPECS}


def normalize_language(name: str) -> str:
    lowered = name.strip().lower()
    return _LANGUAGE_ALIASES.get(lowered, lowered)


def spec_for_path(file_path: str) -> Optional[LanguageSpec]:
    ext = PurePosixPath(file_path).suffix.lower()
    return _EXT_TO_SPEC.get(ext)


def spec_for_name(name: str) -> Optional[LanguageSpec]:
    return _NAME_TO_SPEC.get(normalize_language(name))
