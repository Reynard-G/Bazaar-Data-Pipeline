"""Keeps the repository mostly code: limits on markdown, docstrings and comment blocks."""

import ast
import subprocess
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README_LINES = 100
DOCSTRING_LINES = 6
COMMENT_BLOCK_LINES = 4


def repository_files(pattern):
    """Files git tracks or would add, so a new one is checked before it is committed."""
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", pattern],
        cwd=ROOT, check=True, capture_output=True, text=True,
    ).stdout
    return sorted(name for name in set(listed.split("\0")) if name and (ROOT / name).exists())


def docstring_lengths(source):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if ast.get_docstring(node) is not None:
                docstring = node.body[0]
                yield docstring.lineno, docstring.end_lineno - docstring.lineno + 1


def comment_block_lengths(path):
    with path.open("rb") as source:
        lines = [
            token.start[0]
            for token in tokenize.tokenize(source.readline)
            if token.type == tokenize.COMMENT and token.line.lstrip().startswith("#")
        ]
    blocks = []
    for line in lines:
        if blocks and line == sum(blocks[-1]):
            blocks[-1][1] += 1
        else:
            blocks.append([line, 1])
    return blocks


def test_the_readme_is_the_only_markdown_and_stays_short():
    assert repository_files("*.md") == ["README.md"]
    assert len((ROOT / "README.md").read_text().splitlines()) <= README_LINES


def test_docstrings_stay_short():
    assert [
        f"{name}:{line} has {length} lines"
        for name in repository_files("*.py")
        for line, length in docstring_lengths((ROOT / name).read_text())
        if length > DOCSTRING_LINES
    ] == []


def test_comment_blocks_stay_short():
    assert [
        f"{name}:{line} has {length} lines"
        for name in repository_files("*.py")
        for line, length in comment_block_lengths(ROOT / name)
        if length > COMMENT_BLOCK_LINES
    ] == []
