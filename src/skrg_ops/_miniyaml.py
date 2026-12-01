"""A minimal, dependency-free YAML loader.

This supports only the subset of YAML used by this project's ``config.yaml``:

* nested block mappings (``key: value`` with indentation)
* block sequences (``- item``) of scalars or mappings
* scalar types: ``int``, ``float``, ``bool``, ``null`` and ``str``
* ``#`` comments (whole-line and trailing)
* single- and double-quoted scalars and keys

It intentionally does NOT support flow collections except simple inline lists
of scalars (``[1, 2]``), anchors, aliases, multi-line scalars, or tags. It is a
fallback for environments where PyYAML is not installed; when PyYAML IS present,
``skrg_ops.config`` uses it instead.
"""

from __future__ import annotations

from typing import Any

__all__ = ["safe_load"]

_Node = dict[str, Any] | list[Any]


def safe_load(text: str) -> Any:
    """Parse a YAML document into Python objects.

    Returns a ``dict`` / ``list`` / scalar mirroring ``yaml.safe_load`` for the
    supported subset. Returns ``None`` for an empty document.
    """
    lines = _logical_lines(text)
    if not lines:
        return None
    value, index = _parse_block(lines, 0, lines[0][0])
    if index != len(lines):
        raise ValueError("miniyaml: could not parse entire document")
    return value


def _logical_lines(text: str) -> list[tuple[int, str]]:
    """Return ``(indent, content)`` for each significant line.

    Blank lines and full-line comments are dropped. ``content`` keeps any
    trailing comment so that quoted ``#`` characters are handled by the scalar
    parser rather than stripped blindly here.
    """
    result: list[tuple[int, str]] = []
    for raw in text.splitlines():
        if "\t" in (raw[: len(raw) - len(raw.lstrip(" \t"))]):
            raise ValueError("miniyaml: tabs are not allowed for indentation")
        stripped = raw.lstrip(" ")
        indent = len(raw) - len(stripped)
        if not stripped or stripped.startswith("#"):
            continue
        result.append((indent, stripped.rstrip()))
    return result


def _parse_block(lines: list[tuple[int, str]], start: int, indent: int) -> tuple[_Node, int]:
    """Parse a mapping or sequence block at the given indentation."""
    first = lines[start][1]
    if first.startswith("- "):
        return _parse_sequence(lines, start, indent)
    return _parse_mapping(lines, start, indent)


def _parse_mapping(
    lines: list[tuple[int, str]], start: int, indent: int
) -> tuple[dict[str, Any], int]:
    mapping: dict[str, Any] = {}
    index = start
    while index < len(lines):
        line_indent, content = lines[index]
        if line_indent < indent:
            break
        if line_indent > indent:
            raise ValueError(f"miniyaml: unexpected indent in mapping: {content!r}")
        if content.startswith("- "):
            raise ValueError(f"miniyaml: sequence item inside mapping: {content!r}")

        key_part, sep, value_part = _split_key(content)
        if not sep:
            raise ValueError(f"miniyaml: expected 'key: value' but got {content!r}")
        key = _parse_scalar(key_part)
        value_part = value_part.strip()

        if value_part == "":
            # Nested block (mapping or sequence) on following, deeper lines.
            if index + 1 < len(lines) and lines[index + 1][0] > indent:
                child, index = _parse_block(lines, index + 1, lines[index + 1][0])
                mapping[str(key)] = child
                continue
            # A key with an empty value and no deeper block means null.
            mapping[str(key)] = None
            index += 1
            continue

        mapping[str(key)] = _parse_inline_value(value_part)
        index += 1
    return mapping, index


def _parse_sequence(lines: list[tuple[int, str]], start: int, indent: int) -> tuple[list[Any], int]:
    items: list[Any] = []
    index = start
    while index < len(lines):
        line_indent, content = lines[index]
        if line_indent < indent or not content.startswith("- "):
            break
        if line_indent > indent:
            raise ValueError(f"miniyaml: unexpected indent in sequence: {content!r}")

        remainder = content[2:].strip()
        key_part, sep, value_part = _split_key(remainder)
        if sep:
            # Inline start of a mapping item, e.g. "- name: G1".
            item: dict[str, Any] = {}
            key = str(_parse_scalar(key_part))
            value_part = value_part.strip()
            if value_part:
                item[key] = _parse_inline_value(value_part)
            else:
                item[key] = None
            index += 1
            # Continuation mapping keys are indented past the dash.
            child_indent = indent + 2
            while index < len(lines) and lines[index][0] >= child_indent:
                if lines[index][1].startswith("- "):
                    break
                extra, index = _parse_mapping(lines, index, lines[index][0])
                item.update(extra)
                break
            items.append(item)
        else:
            items.append(_parse_inline_value(remainder))
            index += 1
    return items, index


def _split_key(content: str) -> tuple[str, bool, str]:
    """Split ``content`` at the first top-level ``:`` separator."""
    in_single = False
    in_double = False
    for i, char in enumerate(content):
        if char == "'" and not in_double:
            in_single = not in_single
        elif char == '"' and not in_single:
            in_double = not in_double
        elif char == ":" and not in_single and not in_double:
            after = content[i + 1 :]
            if after == "" or after[0] in (" ", "\t"):
                return content[:i], True, after
    return content, False, ""


def _parse_inline_value(text: str) -> Any:
    text = text.strip()
    if text.startswith("["):
        text = _strip_comment(text).strip()
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part.strip()) for part in _split_flow(inner)]
    return _parse_scalar(text)


def _split_flow(inner: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    for char in inner:
        if char == "'" and not in_double:
            in_single = not in_single
            buf.append(char)
        elif char == '"' and not in_single:
            in_double = not in_double
            buf.append(char)
        elif char == "," and not in_single and not in_double:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(char)
    if buf:
        parts.append("".join(buf))
    return parts


def _parse_scalar(token: str) -> Any:
    token = _strip_comment(token).strip()
    if len(token) >= 2 and token[0] == token[-1] and token[0] in ("'", '"'):
        return token[1:-1]
    if token == "" or token in ("null", "~", "Null", "NULL"):
        return None
    lowered = token.lower()
    if lowered in ("true", "yes"):
        return True
    if lowered in ("false", "no"):
        return False
    try:
        return int(token)
    except ValueError:
        pass
    try:
        return float(token)
    except ValueError:
        pass
    return token


def _strip_comment(token: str) -> str:
    """Remove an unquoted trailing ``#`` comment from a scalar token."""
    in_single = False
    in_double = False
    for i, char in enumerate(token):
        if char == "'" and not in_double:
            in_single = not in_single
        elif char == '"' and not in_single:
            in_double = not in_double
        elif char == "#" and not in_single and not in_double:
            if i == 0 or token[i - 1] in (" ", "\t"):
                return token[:i]
    return token
