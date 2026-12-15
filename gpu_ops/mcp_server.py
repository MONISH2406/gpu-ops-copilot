"""MCP server: lets an AI assistant (Claude Desktop, Claude Code, ...) read the
GPU, the incident log and the SOPs as tools. Read-only on purpose: an AI can
look and explain, but cannot change anything.

    python -m gpu_ops.mcp_server        # stdio transport
"""
from mcp.server.mcpserver import MCPServer

from gpu_ops import copilot, db, nvsmi

server = MCPServer(
    "gpu-ops",
    instructions="Read-only tools for GPU health, incidents and operating procedures.",
)


@server.tool()
def gpu_status() -> list[dict]:
    """Live reading of every GPU from nvidia-smi: temperature, power, utilization, memory, clocks."""
    return nvsmi.query()


@server.tool()
def list_incidents(limit: int = 10) -> list[dict]:
    """Most recent incidents, newest first, without the full reports."""
    return [{k: v for k, v in i.items() if k != "report"} for i in db.latest(limit)]


@server.tool()
def get_incident(incident_id: int) -> dict:
    """One incident with its report."""
    return db.get(incident_id) or {"error": f"No incident {incident_id}"}


@server.tool()
def search_sop(question: str) -> list[dict]:
    """The operating-procedure sections most relevant to a question (needs Ollama for embeddings)."""
    return copilot.retrieve(question, k=3)


if __name__ == "__main__":
    server.run()
