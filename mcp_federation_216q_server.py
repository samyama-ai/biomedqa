#!/usr/bin/env python3
"""Model Context Protocol (MCP) Server for the 328.2M-Node / 1.44B-Edge Federated Samyama Graph Store.

Designed for billion-edge scale (`samyama-demo-ops#93`, `biomedqa#8`):
  1. Uses `O(1)` HTTP catalog endpoints (`GET /api/status` & `GET /api/schema`) for sub-50ms startup
     introspection across `328,154,929` nodes and `1,441,890,594` edges (avoiding `O(|E|)` startup scans).
  2. Enforces strict read-only Cypher execution (`is_readonly_cypher`) so zero nodes or edges can ever
     be mutated or deleted by an MCP tool invocation ("save all the nodes at all times").
  3. Exposes standard Samyama MCP tools (`schema_info`, `cypher_query`) alongside typed Federation
     MCP tools (`federation_vital_signs`, `inspect_cross_kg_entity`, `cell_state_similarity_panel`,
     `run_federation_query`).
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from typing import Any
import urllib.error
import urllib.request

os.environ.setdefault("FASTMCP_SHOW_SERVER_BANNER", "false")
os.environ.setdefault("FASTMCP_CHECK_FOR_UPDATES", "off")
os.environ.setdefault("FASTMCP_LOG_LEVEL", "WARNING")

import logging
logging.getLogger("mcp").setLevel(logging.WARNING)
logging.getLogger("fastmcp").setLevel(logging.WARNING)

from fastmcp import FastMCP

ENGINE_URL = os.environ.get("ENGINE_URL", "http://127.0.0.1:8080").rstrip("/")
GRAPH_NAME = os.environ.get("SAMYAMA_GRAPH", "default")

_WRITE_KEYWORDS_RE = re.compile(
    r"\b(?:CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|FOREACH|LOAD\s+CSV|ALTER|TRUNCATE|INSERT|UPDATE)\b",
    re.IGNORECASE,
)


def is_readonly_cypher(cypher: str) -> bool:
    """Reject any mutating Cypher statement before sending to Samyama."""
    scrubbed = re.sub(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'', '""', cypher or "")
    return bool(scrubbed.strip()) and not bool(_WRITE_KEYWORDS_RE.search(scrubbed))


def _http_get_json(path: str, timeout: float = 30.0) -> dict[str, Any]:
    req = urllib.request.Request(f"{ENGINE_URL}{path}", headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_query_readonly(cypher: str, timeout: float = 300.0) -> tuple[dict[str, Any], float]:
    if not is_readonly_cypher(cypher):
        raise ValueError("Mutating Cypher statements are blocked by the read-only MCP safety gate.")
    payload = json.dumps({"query": cypher, "graph": GRAPH_NAME}).encode("utf-8")
    req = urllib.request.Request(
        f"{ENGINE_URL}/api/query",
        data=payload,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            ms = (time.perf_counter() - t0) * 1000.0
            return json.loads(raw), ms
    except urllib.error.HTTPError as exc:
        ms = (time.perf_counter() - t0) * 1000.0
        body = exc.read().decode("utf-8", errors="replace")
        try:
            err_json = json.loads(body)
        except Exception:
            err_json = {"error": body or f"HTTP {exc.code}"}
        if "error" not in err_json:
            err_json["error"] = body or f"HTTP {exc.code}"
        return err_json, ms


mcp = FastMCP("Samyama Federation 328.2M-Node Graph MCP")


@mcp.tool()
def federation_vital_signs() -> str:
    """Return O(1) live node/edge counts, engine version, AST cache stats, and top labels by cardinality."""
    status = _http_get_json("/api/status")
    schema = _http_get_json("/api/schema")
    node_types = sorted(
        schema.get("node_types", []),
        key=lambda x: int(x.get("count", 0)),
        reverse=True,
    )
    edge_types = sorted(
        schema.get("edge_types", []),
        key=lambda x: int(x.get("count", 0)),
        reverse=True,
    )
    storage = status.get("storage", {})
    return json.dumps(
        {
            "engine_url": ENGINE_URL,
            "version": status.get("version", "unknown"),
            "status": status.get("status", "unknown"),
            "total_nodes": storage.get("nodes", schema.get("total_nodes", 0)),
            "total_edges": storage.get("edges", schema.get("total_edges", 0)),
            "node_label_count": len(node_types),
            "edge_type_count": len(edge_types),
            "top_node_labels": [
                {"label": nt.get("label"), "count": nt.get("count")} for nt in node_types[:12]
            ],
            "top_edge_types": [
                {"type": et.get("type"), "count": et.get("count")} for et in edge_types[:12]
            ],
            "ast_cache": status.get("cache", {}),
        },
        default=str,
    )


@mcp.tool()
def schema_info() -> str:
    """Return the complete O(1) live graph schema (node types, edge types, properties, and counts)."""
    schema = _http_get_json("/api/schema", timeout=60.0)
    return json.dumps(schema, default=str)


@mcp.tool()
def cypher_query(cypher: str, max_rows: int = 25) -> str:
    """Execute a read-only Cypher query against the federated Samyama Graph store."""
    try:
        res, ms = _http_query_readonly(cypher)
    except Exception as exc:
        return json.dumps({"error": str(exc)})
    if "error" in res:
        return json.dumps({"error": res["error"], "latency_ms": round(ms, 2)})
    cols = res.get("columns", [])
    recs = res.get("records", [])
    shown = [dict(zip(cols, r)) for r in recs[: max(1, max_rows)]]
    return json.dumps(
        {
            "columns": cols,
            "total_rows": len(recs),
            "latency_ms": round(ms, 2),
            "rows": shown,
            "truncated": len(recs) > len(shown),
        },
        default=str,
    )


@mcp.tool()
def inspect_cross_kg_entity(label: str, key_property: str, key_value: str) -> str:
    """Inspect a harmonized cross-KG node (_sgaf_id, _source_kg, properties, and incident edge counts)."""
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", label) or not re.match(
        r"^[A-Za-z_][A-Za-z0-9_]*$", key_property
    ):
        return json.dumps({"error": "Invalid identifier"})
    esc_val = key_value.replace("\\", "\\\\").replace("'", "\\'")
    q = (
        f"MATCH (n:{label} {{{key_property}: '{esc_val}'}}) "
        "OPTIONAL MATCH (n)-[r]-() "
        "RETURN n._sgaf_id AS sgaf_id, n._source_kg AS source_kg, keys(n) AS prop_keys, count(r) AS incident_edges LIMIT 5"
    )
    res, ms = _http_query_readonly(q)
    if "error" in res:
        return json.dumps({"error": res["error"], "latency_ms": round(ms, 2)})
    cols = res.get("columns", [])
    rows = [dict(zip(cols, r)) for r in res.get("records", [])]
    return json.dumps({"label": label, "lookup": {key_property: key_value}, "latency_ms": round(ms, 2), "matches": rows}, default=str)


@mcp.tool()
def run_federation_query(query_id: str, suite: str, name: str, cypher: str, sample_limit: int = 3) -> str:
    """Execute a benchmark query via MCP and return full row count, latency, and compact sample rows."""
    try:
        res, ms = _http_query_readonly(cypher)
    except Exception as exc:
        return json.dumps(
            {
                "query_id": query_id,
                "suite": suite,
                "name": name,
                "status": "error",
                "error": str(exc),
                "row_count": 0,
                "latency_ms": 0.0,
                "sample_rows": [],
            }
        )
    if "error" in res:
        return json.dumps(
            {
                "query_id": query_id,
                "suite": suite,
                "name": name,
                "status": "error",
                "error": str(res["error"])[:240],
                "row_count": 0,
                "latency_ms": round(ms, 2),
                "sample_rows": [],
            }
        )
    cols = res.get("columns", [])
    recs = res.get("records", [])
    samples = [dict(zip(cols, r)) for r in recs[: max(1, sample_limit)]]
    return json.dumps(
        {
            "query_id": query_id,
            "suite": suite,
            "name": name,
            "status": "ok",
            "columns": cols,
            "row_count": len(recs),
            "latency_ms": round(ms, 2),
            "sample_rows": samples,
        },
        default=str,
    )


if __name__ == "__main__":
    if "--list-tools" in sys.argv:
        print("federation_vital_signs\nschema_info\ncypher_query\ninspect_cross_kg_entity\nrun_federation_query")
    else:
        mcp.run(show_banner=False)
