"""Smoke tests: the package imports and the pinned runtime/library assumptions hold."""

import sys

import agentic_sre


def test_package_imports() -> None:
    assert agentic_sre.__version__


def test_python_version_is_pinned_314() -> None:
    assert sys.version_info[:2] == (3, 14)


def test_core_library_apis_exist() -> None:
    """Guards the APIs our design relies on (see docs/decisions/0001, 0003, 0006)."""
    from mcp.server.mcpserver import MCPServer  # mcp 2.x name (formerly FastMCP)
    from strands import Agent
    from strands.models.anthropic import AnthropicModel
    from strands.models.bedrock import BedrockModel
    from strands.tools.executors import ConcurrentToolExecutor
    from strands.tools.mcp import MCPClient
    from strands.vended_plugins.skills import AgentSkills

    assert all(
        [
            MCPServer,
            Agent,
            AnthropicModel,
            BedrockModel,
            ConcurrentToolExecutor,
            MCPClient,
            AgentSkills,
        ]
    )
