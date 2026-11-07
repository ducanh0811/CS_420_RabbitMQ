"""Enforce import boundaries so parallel implementations cannot couple layers silently."""

import ast
import sys
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[2] / "src" / "ai_task_assistant"


def imports(path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"Use absolute imports: {path}"
            if node.module:
                yield node.module


@pytest.mark.parametrize("path", sorted((SOURCE / "domain").rglob("*.py")), ids=lambda p: p.name)
def test_domain_uses_only_stdlib_and_domain(path):
    for module in imports(path):
        assert module.split(".")[0] in sys.stdlib_module_names or module.startswith(
            "ai_task_assistant.domain"
        ), f"Domain imported {module} in {path}"


@pytest.mark.parametrize("layer", ["application", "features", "contracts"])
def test_shared_layers_do_not_import_adapters_or_composition(layer):
    forbidden = (
        "ai_task_assistant.adapters",
        "ai_task_assistant.bootstrap",
        "ai_task_assistant.entrypoints",
    )
    for path in (SOURCE / layer).rglob("*.py"):
        for module in imports(path):
            assert not module.startswith(forbidden), f"{path} imports {module}"
            if layer == "application":
                assert not module.startswith("ai_task_assistant.features"), path
