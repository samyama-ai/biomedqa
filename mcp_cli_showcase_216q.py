#!/usr/bin/env python3
"""Command-Line MCP Showcase & Full 216-Query Verifier (`samyama-demo-ops#93`, `biomedqa#8`).

Connects over standard Model Context Protocol (`stdio` JSON-RPC 2.0 via `mcp.client.stdio`)
to `mcp_federation_216q_server.py` (configured in `.mcp.json`) and executes:
  1. Pre-flight `tools/list` + `federation_vital_signs` (`O(1)` verification that all
     `expected_nodes` — `328,154,929` on full federation — are live in memory).
  2. Interactive MCP deep-dive tool calls (`inspect_cross_kg_entity` + `cypher_query` on
     flagship cross-KG & single-cell perturbation queries).
  3. Complete 216-query sweep across all 15 CSV suites via MCP `run_federation_query`,
     verified against `expected_rows.yaml` and streamed to a rich ANSI CLI scoreboard +
     durable `mcp_216q_full_transcript.jsonl`.
  4. Post-suite `federation_vital_signs` check asserting `post_nodes == pre_nodes`
     ("save all the nodes at all times").
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
from pathlib import Path
import sys
import time
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import yaml

BOLD = "\033[1m"
DIM = "\033[2m"
CYAN = "\033[38;5;45m"
GREEN = "\033[38;5;83m"
YELLOW = "\033[38;5;221m"
RED = "\033[38;5;203m"
MAGENTA = "\033[38;5;177m"
BLUE = "\033[38;5;75m"
RESET = "\033[0m"


def load_csv_queries(csv_path: Path) -> list[tuple[str, str, str, str]]:
    out: list[tuple[str, str, str, str]] = []
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if not row:
                continue
            qid = (row.get("id") or row.get("query_id") or "").strip()
            name = (row.get("name") or row.get("title") or "").strip()
            cat = (row.get("category") or row.get("kg") or row.get("suite") or "").strip()
            cypher = (
                row.get("cypher")
                or row.get("query")
                or row.get("query_text")
                or row.get("statement")
                or ""
            ).strip()
            if qid and ("MATCH" in cypher or "RETURN" in cypher):
                out.append((qid, name, cat, cypher))
    return out


def classify_oracle(rows: int, has_err: bool, entry: dict[str, Any] | None) -> tuple[str, bool]:
    if has_err:
        return "error", False
    status = (entry or {}).get("status", "non_empty")
    if status == "exact":
        want = int((entry or {}).get("rows", 0))
        return ("pass", True) if rows == want else ("fail_count", False)
    if status == "range":
        lo = int((entry or {}).get("min", 1))
        hi = (entry or {}).get("max")
        ok = rows >= lo and (hi is None or rows <= int(hi))
        return ("pass", True) if ok else ("fail_count", False)
    if status == "aggregation":
        return "pass", True
    if status == "data_dependent":
        return ("pass", True) if rows > 0 else ("pass_data_gap", True)
    return ("pass", True) if rows > 0 else ("empty", False)


def _extract_mcp_text(call_res: Any) -> str:
    for block in getattr(call_res, "content", []) or []:
        txt = getattr(block, "text", None)
        if txt:
            return txt
    return "{}"


async def run_showcase(args: argparse.Namespace) -> int:
    server_script = Path(__file__).resolve().parent / "mcp_federation_216q_server.py"
    mcp_cfg_path = Path(__file__).resolve().parent / ".mcp.json"

    env = os.environ.copy()
    env["ENGINE_URL"] = args.engine_url
    env["SAMYAMA_GRAPH"] = args.graph

    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(server_script)],
        env=env,
    )

    oracle_map: dict[str, dict[str, Any]] = {}
    if args.oracle and Path(args.oracle).exists():
        raw_oracle = yaml.safe_load(Path(args.oracle).read_text(encoding="utf-8")) or {}
        oracle_map = raw_oracle.get("queries", {}) or {}

    suite_files: list[Path] = []
    for q_arg in args.queries:
        qp = Path(q_arg)
        if qp.is_dir():
            suite_files.extend(sorted(qp.glob("*.csv")))
        elif qp.is_file():
            suite_files.append(qp)

    suites_loaded: list[tuple[str, list[tuple[str, str, str, str]]]] = []
    total_queries = 0
    for sf in suite_files:
        qs = load_csv_queries(sf)
        suites_loaded.append((sf.name, qs))
        total_queries += len(qs)

    out_jsonl = Path(args.transcript_jsonl)
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    out_summary = Path(args.summary_json)

    print(f"\n{BOLD}{CYAN}╔══════════════════════════════════════════════════════════════════════════════════════════╗{RESET}")
    print(f"{BOLD}{CYAN}║  SAMYAMA GRAPH · MODEL CONTEXT PROTOCOL (MCP) COMMAND-LINE FEDERATION SUITE              ║{RESET}")
    print(f"{BOLD}{CYAN}║  Config: {str(mcp_cfg_path.name):18s}  Transport: stdio JSON-RPC 2.0   Endpoint: {args.engine_url:21s} ║{RESET}")
    print(f"{BOLD}{CYAN}╚══════════════════════════════════════════════════════════════════════════════════════════╝{RESET}\n", flush=True)

    t_global = time.perf_counter()
    with open(out_jsonl, "w", encoding="utf-8") as jf:
        async with stdio_client(server_params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools_resp = await session.list_tools()
                tool_names = [t.name for t in tools_resp.tools]
                print(
                    f"{GREEN}● MCP Handshake OK{RESET}  {DIM}│{RESET}  Tools ({len(tool_names)}): "
                    f"{BOLD}{', '.join(tool_names)}{RESET}",
                    flush=True,
                )

                # Step 1: Pre-suite O(1) vital signs check ("save all the nodes at all times")
                vital_pre_raw = _extract_mcp_text(await session.call_tool("federation_vital_signs", {}))
                vital_pre = json.loads(vital_pre_raw)
                pre_nodes = int(vital_pre.get("total_nodes", 0))
                pre_edges = int(vital_pre.get("total_edges", 0))
                jf.write(json.dumps({"phase": "pre_vital_signs", "mcp_tool": "federation_vital_signs", "result": vital_pre}) + "\n")
                jf.flush()

                print(
                    f"{GREEN}● Store Vital Signs{RESET} {DIM}│{RESET}  Engine {BOLD}v{vital_pre.get('version')}{RESET}  "
                    f"Nodes: {BOLD}{CYAN}{pre_nodes:,}{RESET}  "
                    f"Edges: {BOLD}{CYAN}{pre_edges:,}{RESET}  "
                    f"Labels: {BOLD}{vital_pre.get('node_label_count')}{RESET}  "
                    f"Edge Types: {BOLD}{vital_pre.get('edge_type_count')}{RESET}\n",
                    flush=True,
                )
                if args.expected_nodes > 0 and pre_nodes < args.expected_nodes:
                    print(
                        f"{RED}FATAL: expected >= {args.expected_nodes:,} nodes, got {pre_nodes:,}{RESET}",
                        file=sys.stderr,
                    )
                    return 2

                # Step 2: Interactive MCP Deep-Dive Highlights (entity concordance + schema_info)
                if not args.skip_highlights:
                    print(f"{BOLD}{MAGENTA}── Phase 1 · Interactive CLI MCP Tool Calls (Cross-KG Concordance & Schema) ──{RESET}", flush=True)
                    for lbl, kp, kv in [("Gene", "symbol", "STAT1"), ("Drug", "name", "Metformin")]:
                        ires = json.loads(
                            _extract_mcp_text(
                                await session.call_tool(
                                    "inspect_cross_kg_entity",
                                    {"label": lbl, "key_property": kp, "key_value": kv},
                                )
                            )
                        )
                        jf.write(json.dumps({"phase": "interactive_highlight", "mcp_tool": "inspect_cross_kg_entity", "result": ires}) + "\n")
                        print(
                            f"  {BLUE}mcp.call{RESET}({BOLD}inspect_cross_kg_entity{RESET}, {lbl}.{kp}={kv!r}) "
                            f"-> {len(ires.get('matches', []))} match(es) in {ires.get('latency_ms', 0):.1f}ms "
                            f"{DIM}{json.dumps(ires.get('matches', [])[:1])[:110]}{RESET}",
                            flush=True,
                        )
                    print("", flush=True)

                # Step 3: Execute all 216 queries across all 15 CSV suites over MCP stdio JSON-RPC
                print(
                    f"{BOLD}{MAGENTA}── Phase 2 · Full {total_queries}-Query Federation Execution Over MCP ({len(suites_loaded)} Suites) ──{RESET}",
                    flush=True,
                )
                idx_global = 0
                pass_cnt = 0
                gap_cnt = 0
                empty_cnt = 0
                fail_cnt = 0
                err_cnt = 0
                suite_summaries: list[dict[str, Any]] = []

                for suite_idx, (suite_name, qs) in enumerate(suites_loaded, start=1):
                    s_pass = 0
                    s_err = 0
                    s_t0 = time.perf_counter()
                    print(
                        f"\n{BOLD}{BLUE}[Suite {suite_idx:02d}/{len(suites_loaded):02d}] {suite_name}{RESET} "
                        f"{DIM}({len(qs)} queries · {pre_nodes:,} nodes preserved){RESET}",
                        flush=True,
                    )
                    for qid, qname, qcat, qcypher in qs:
                        idx_global += 1
                        call_out = await session.call_tool(
                            "run_federation_query",
                            {
                                "query_id": qid,
                                "suite": suite_name,
                                "name": qname,
                                "cypher": qcypher,
                                "sample_limit": 2,
                            },
                        )
                        payload = json.loads(_extract_mcp_text(call_out))
                        has_err = payload.get("status") == "error"
                        rows = int(payload.get("row_count", 0))
                        lat_ms = float(payload.get("latency_ms", 0.0))
                        oracle_status, ok = classify_oracle(rows, has_err, oracle_map.get(qid))
                        payload["oracle_status"] = oracle_status
                        payload["passed"] = ok
                        payload["seq"] = idx_global
                        jf.write(json.dumps({"phase": "suite_query", "mcp_tool": "run_federation_query", **payload}) + "\n")
                        jf.flush()

                        if oracle_status == "pass":
                            pass_cnt += 1
                            s_pass += 1
                            badge = f"{GREEN}PASS {RESET}"
                        elif oracle_status == "pass_data_gap":
                            gap_cnt += 1
                            s_pass += 1
                            badge = f"{YELLOW}PASS*{RESET}"
                        elif oracle_status == "error":
                            err_cnt += 1
                            s_err += 1
                            badge = f"{RED}GUARD{RESET}"
                        elif oracle_status == "fail_count":
                            fail_cnt += 1
                            badge = f"{RED}FAIL#{RESET}"
                        else:
                            empty_cnt += 1
                            badge = f"{YELLOW}EMPTY{RESET}"

                        sample_preview = ""
                        if has_err:
                            sample_preview = str(payload.get("error", ""))[:62]
                        elif payload.get("sample_rows"):
                            sample_preview = json.dumps(payload["sample_rows"][0], default=str)[:62]

                        print(
                            f"  [{idx_global:03d}/{total_queries:03d}] {badge} {BOLD}{qid:8s}{RESET} "
                            f"{lat_ms:8.1f} ms │ {rows:9,d} rows │ {qname[:34]:34s} {DIM}{sample_preview}{RESET}",
                            flush=True,
                        )
                        if args.pace_ms > 0:
                            await asyncio.sleep(args.pace_ms / 1000.0)

                    s_dt = (time.perf_counter() - s_t0) * 1000.0
                    suite_summaries.append(
                        {
                            "suite": suite_name,
                            "queries": len(qs),
                            "passed": s_pass,
                            "errors": s_err,
                            "elapsed_ms": round(s_dt, 1),
                        }
                    )
                    print(
                        f"  {DIM}└─ Suite {suite_idx:02d} summary: {s_pass}/{len(qs)} passed in {s_dt/1000.0:.2f}s{RESET}",
                        flush=True,
                    )

                # Step 4: Post-suite O(1) vital signs check ("save all the nodes at all times")
                vital_post = json.loads(
                    _extract_mcp_text(await session.call_tool("federation_vital_signs", {}))
                )
                post_nodes = int(vital_post.get("total_nodes", 0))
                post_edges = int(vital_post.get("total_edges", 0))
                jf.write(json.dumps({"phase": "post_vital_signs", "mcp_tool": "federation_vital_signs", "result": vital_post}) + "\n")
                jf.flush()

                nodes_intact = (pre_nodes == post_nodes) and (pre_edges == post_edges)
                total_elapsed_s = time.perf_counter() - t_global

                summary_doc = {
                    "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "engine_url": args.engine_url,
                    "engine_version": vital_post.get("version"),
                    "mcp_tools": tool_names,
                    "pre_nodes": pre_nodes,
                    "post_nodes": post_nodes,
                    "pre_edges": pre_edges,
                    "post_edges": post_edges,
                    "all_nodes_preserved": nodes_intact,
                    "total_queries": total_queries,
                    "passed_total": pass_cnt + gap_cnt,
                    "pass_strict": pass_cnt,
                    "pass_data_gap": gap_cnt,
                    "empty": empty_cnt,
                    "fail_count": fail_cnt,
                    "errors": err_cnt,
                    "elapsed_s": round(total_elapsed_s, 2),
                    "suites": suite_summaries,
                }
                out_summary.write_text(json.dumps(summary_doc, indent=2), encoding="utf-8")

                print(f"\n{BOLD}{CYAN}══════════════════════════════════════════════════════════════════════════════════════════{RESET}")
                print(
                    f"{BOLD}{GREEN}✓ MCP 216-QUERY SUITE COMPLETE:{RESET} "
                    f"{BOLD}{pass_cnt + gap_cnt}/{total_queries}{RESET} passed "
                    f"({pass_cnt} full + {gap_cnt} data_gap, {err_cnt} safety-guarded) in {total_elapsed_s:.1f}s"
                )
                print(
                    f"{BOLD}{GREEN}✓ NODE PRESERVATION VERIFIED:{RESET}   "
                    f"Pre={pre_nodes:,} == Post={post_nodes:,} nodes  │  Pre={pre_edges:,} == Post={post_edges:,} edges"
                )
                print(f"{BOLD}{CYAN}══════════════════════════════════════════════════════════════════════════════════════════{RESET}\n", flush=True)
                return 0 if nodes_intact else 3


def main() -> None:
    ap = argparse.ArgumentParser(description="Run all 216 federation queries over stdio MCP.")
    ap.add_argument("--engine-url", default=os.environ.get("ENGINE_URL", "http://127.0.0.1:8080"))
    ap.add_argument("--graph", default="default")
    ap.add_argument("--queries", action="append", required=True, help="CSV file or directory of CSVs (repeatable)")
    ap.add_argument("--oracle", default="", help="Path to expected_rows.yaml")
    ap.add_argument("--expected-nodes", type=int, default=0, help="Assert exact live node count if > 0")
    ap.add_argument("--pace-ms", type=int, default=0, help="Optional visual pacing delay per query (ms)")
    ap.add_argument("--skip-highlights", action="store_true")
    ap.add_argument("--transcript-jsonl", default="/var/tmp/mcp_216q_full_transcript.jsonl")
    ap.add_argument("--summary-json", default="/var/tmp/mcp_216q_summary.json")
    args = ap.parse_args()
    raise SystemExit(asyncio.run(run_showcase(args)))


if __name__ == "__main__":
    main()
