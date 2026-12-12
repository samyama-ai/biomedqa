"""BiomedQA agent MCP tool-selection benchmark runner.

Evaluates end-to-end LLM tool selection over the 3-KG BiomedQA typed MCP tool
catalog (`tools/biomedqa_mcp_catalog.json`), scoring three separate metrics on
the 40 BiomedQA pharmacology questions:

1. Tool-selection accuracy   — did the model choose the right MCP tool?
2. Argument-binding accuracy — did the model bind the right entity/filter arguments?
3. End-to-end answer accuracy — did executing the rendered tool template on Samyama
   Graph pass `runner.evaluate_result()`?

Supports OpenAI (`gpt-4o`), OpenAI-compatible local/open-model servers such as
Ollama (`--provider openai --base-url http://127.0.0.1:11434/v1 --model qwen3:8b`),
Anthropic (`--provider anthropic --model claude-sonnet-4-5-20250929`), and
offline mock callables for unit tests.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time
from typing import Any, Callable

import runner


DEFAULT_CATALOG_PATH = Path(__file__).resolve().parent / "tools" / "biomedqa_mcp_catalog.json"

# Ground-truth single-tool + argument oracle for all 40 BiomedQA questions.
SCENARIO_TOOL_ORACLE: dict[str, dict[str, Any]] = {
    # Drug interactions (8)
    "di_001": {"tool": "drug_interactions", "args": {"drug_name": "Acetylsalicylic acid"}},
    "di_002": {"tool": "drug_interactions", "args": {"drug_name": "Metformin"}},
    "di_003": {"tool": "gene_drugs", "args": {"gene_name": "PTGS2"}},
    "di_004": {
        "tool": "interaction_checker",
        "args": {"drug1": "Indomethacin", "drug2": "Acetylsalicylic acid"},
        "symmetric_pair": ("drug1", "drug2"),
    },
    "di_005": {"tool": "drug_interactions", "args": {"drug_name": "Tamoxifen"}},
    "di_006": {"tool": "gene_drugs", "args": {"gene_name": "EGFR"}},
    "di_007": {"tool": "drug_interactions", "args": {"drug_name": "Warfarin"}},
    "di_008": {
        "tool": "interaction_checker",
        "args": {"drug1": "Metformin", "drug2": "Rosiglitazone"},
        "symmetric_pair": ("drug1", "drug2"),
    },
    # Side effects (6)
    "se_001": {"tool": "drug_side_effects", "args": {"drug_name": "Acetylsalicylic acid"}},
    "se_002": {"tool": "side_effect_drugs", "args": {"side_effect": "Nausea"}},
    "se_003": {"tool": "drug_indications", "args": {"drug_name": "Metformin"}},
    "se_004": {
        "tool": "polypharmacy_risk",
        "args": {"drug1": "Acetylsalicylic acid", "drug2": "Metformin"},
        "symmetric_pair": ("drug1", "drug2"),
    },
    "se_005": {"tool": "drug_side_effects", "args": {"drug_name": "Warfarin"}},
    "se_006": {"tool": "side_effect_drug_indications", "args": {"side_effect": "Anaemia"}},
    # Pathway membership (6)
    "pw_001": {"tool": "protein_pathways", "args": {"uniprot_id": "P04637"}},
    "pw_002": {"tool": "pathway_members", "args": {"pathway_name": "Apoptosis"}},
    "pw_003": {"tool": "interaction_partners", "args": {"uniprot_id": "Q9UQ61"}},
    "pw_004": {
        "tool": "shared_pathways",
        "args": {"uniprot1": "P04637", "uniprot2": "P38398"},
        "symmetric_pair": ("uniprot1", "uniprot2"),
    },
    "pw_005": {"tool": "pathway_crosstalk", "args": {"pathway_name": "Cell Cycle"}},
    "pw_006": {"tool": "go_enrichment", "args": {"pathway_name": "Apoptosis"}},
    # Cross-KG joins (8)
    "xkg_001": {"tool": "drug_clinical_trials", "args": {"drug_name": "Metformin"}},
    "xkg_002": {"tool": "drug_target_pathways", "args": {"drug_name": "Metformin"}},
    "xkg_003": {"tool": "drug_target_pathways", "args": {"drug_name": "Warfarin"}},
    "xkg_004": {
        "tool": "condition_trial_counts",
        "args": {"condition": "Breast Cancer"},
        "accepted_arg_values": {"condition": ["breast cancer", "breast"]},
    },
    "xkg_005": {"tool": "trial_adverse_events", "args": {"nct_id": "NCT00835861"}},
    "xkg_006": {"tool": "indication_target_pathways", "args": {"indication": "Diabetes"}},
    "xkg_007": {"tool": "intervention_trial_conditions", "args": {"intervention": "Warfarin"}},
    "xkg_008": {"tool": "drug_target_pathways", "args": {"drug_name": "Acetylsalicylic acid"}},
    # Polypharmacy risk (4)
    "pr_001": {
        "tool": "polypharmacy_risk",
        "args": {"drug1": "Acetylsalicylic acid", "drug2": "Warfarin"},
        "symmetric_pair": ("drug1", "drug2"),
    },
    "pr_002": {
        "tool": "interaction_checker",
        "args": {"drug1": "Metformin", "drug2": "Rosiglitazone"},
        "symmetric_pair": ("drug1", "drug2"),
    },
    "pr_003": {
        "tool": "interaction_checker",
        "args": {"drug1": "Ibuprofen", "drug2": "Naproxen"},
        "symmetric_pair": ("drug1", "drug2"),
    },
    "pr_004": {
        "tool": "interaction_checker",
        "args": {"drug1": "Metformin", "drug2": "Warfarin"},
        "symmetric_pair": ("drug1", "drug2"),
    },
    # Drug classification (4)
    "dc_001": {"tool": "drug_indications", "args": {"drug_name": "Acetylsalicylic acid"}},
    "dc_002": {"tool": "indication_drug_count", "args": {"indication": "Diabetes"}},
    "dc_003": {"tool": "drug_identifiers", "args": {"drug_name": "Tamoxifen"}},
    "dc_004": {"tool": "gene_drug_landscape", "args": {"gene_name": "CYP2D6"}},
    # Adverse events (4)
    "ae_001": {"tool": "top_drugs_by_side_effects", "args": {}},
    "ae_002": {
        "tool": "polypharmacy_risk",
        "args": {"drug1": "Acetylsalicylic acid", "drug2": "Warfarin"},
        "symmetric_pair": ("drug1", "drug2"),
    },
    "ae_003": {"tool": "side_effect_drugs", "args": {"side_effect": "Dizziness"}},
    "ae_004": {"tool": "gene_target_side_effects", "args": {"gene_name": "PTGS1"}},
}


def load_tool_catalog(path: Path = DEFAULT_CATALOG_PATH) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _escape_cypher_str(value: Any) -> str:
    s = str(value).strip()
    return s.replace("\\", "\\\\").replace("'", "\\'")


def render_tool_cypher(tool_def: dict[str, Any], arguments: dict[str, Any]) -> str:
    """Bind typed arguments into a tool's parameterized Cypher template safely."""
    bound: dict[str, Any] = {}
    for param in tool_def.get("parameters", []):
        pname = param["name"]
        ptype = param.get("type", "string")
        if pname in arguments and arguments[pname] is not None and str(arguments[pname]).strip() != "":
            raw_val = arguments[pname]
        elif not param.get("required", False) and "default" in param:
            raw_val = param["default"]
        else:
            raise ValueError(f"Missing required parameter '{pname}' for tool '{tool_def['name']}'")

        if ptype == "integer":
            bound[pname] = max(1, min(1000, int(raw_val)))
        else:
            bound[pname] = _escape_cypher_str(raw_val)

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        return str(bound[key]) if key in bound else match.group(0)

    return re.sub(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", _replace, tool_def["cypher_template"])


def _norm(val: Any) -> str:
    return " ".join(str(val).strip().lower().split())


def score_tool_selection(
    scenario_id: str,
    selected_tool: str | None,
    selected_args: dict[str, Any] | None,
) -> dict[str, Any]:
    """Score tool selection and argument binding against SCENARIO_TOOL_ORACLE."""
    oracle = SCENARIO_TOOL_ORACLE[scenario_id]
    expected_tool = oracle["tool"]
    expected_args: dict[str, Any] = oracle["args"]
    args = selected_args or {}

    tool_ok = (selected_tool or "").strip() == expected_tool
    if not tool_ok:
        return {
            "tool_selection_passed": False,
            "argument_binding_passed": False,
            "expected_tool": expected_tool,
            "expected_args": expected_args,
        }

    sym = oracle.get("symmetric_pair")
    if sym is not None:
        k1, k2 = sym
        expected_pair = {_norm(expected_args[k1]), _norm(expected_args[k2])}
        actual_pair = {_norm(args.get(k1, "")), _norm(args.get(k2, ""))}
        args_ok = actual_pair == expected_pair
    else:
        accepted_map: dict[str, list[str]] = oracle.get("accepted_arg_values", {})
        args_ok = True
        for k, exp_v in expected_args.items():
            got_v = _norm(args.get(k, ""))
            if k in accepted_map:
                if got_v not in [_norm(x) for x in accepted_map[k]]:
                    args_ok = False
                    break
            elif got_v != _norm(exp_v):
                args_ok = False
                break

    return {
        "tool_selection_passed": True,
        "argument_binding_passed": args_ok,
        "expected_tool": expected_tool,
        "expected_args": expected_args,
    }


def _to_json_schema(tool_def: dict[str, Any]) -> dict[str, Any]:
    props: dict[str, Any] = {}
    req: list[str] = []
    for p in tool_def.get("parameters", []):
        json_type = "integer" if p.get("type") == "integer" else "string"
        prop: dict[str, Any] = {
            "type": json_type,
            "description": p.get("description", ""),
        }
        if "default" in p:
            prop["default"] = p["default"]
        props[p["name"]] = prop
        if p.get("required", False):
            req.append(p["name"])
    return {
        "type": "object",
        "properties": props,
        "required": req,
        "additionalProperties": False,
    }


SYSTEM_PROMPT = (
    "You are a biomedical pharmacology assistant connected to three merged knowledge "
    "graphs (Drug Interactions, Pathways, and Clinical Trials) through typed MCP tools. "
    "Select the single best MCP tool for the user's question and bind exact entity "
    "names, gene symbols, UniProt accessions (e.g. P04637), or NCT IDs as stated in "
    "the question. Do not invent synonyms when an exact drug or pathway name is given."
)


def _extract_json_fallback(text: str) -> dict[str, Any]:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    m = re.search(r"\{.*\}", cleaned, flags=re.S)
    if not m:
        return {"tool": None, "arguments": {}, "error": f"No JSON found in: {cleaned[:160]}"}
    data = json.loads(m.group(0))
    return {
        "tool": data.get("tool") or data.get("name"),
        "arguments": data.get("arguments") or data.get("parameters") or {},
    }


def make_openai_selector(
    model: str,
    base_url: str | None = None,
    api_key: str | None = None,
) -> Callable[[str, list[dict[str, Any]]], dict[str, Any]]:
    from openai import OpenAI

    resolved_key = api_key or os.environ.get("OPENAI_API_KEY") or ("ollama" if base_url else None)
    client = OpenAI(api_key=resolved_key, base_url=base_url)

    def select(question: str, tools: list[dict[str, Any]]) -> dict[str, Any]:
        oai_tools = [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t["description"],
                    "parameters": _to_json_schema(t),
                },
            }
            for t in tools
        ]
        try:
            kwargs: dict[str, Any] = {
                "model": model,
                "temperature": 0,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": question},
                ],
                "tools": oai_tools,
                "tool_choice": "required",
            }
            if base_url and "11434" in base_url and model.startswith("qwen3"):
                kwargs["extra_body"] = {"think": False}
            resp = client.chat.completions.create(**kwargs)
            msg = resp.choices[0].message
            if msg.tool_calls:
                tc = msg.tool_calls[0]
                parsed_args = (
                    json.loads(tc.function.arguments)
                    if isinstance(tc.function.arguments, str)
                    else (tc.function.arguments or {})
                )
                return {"tool": tc.function.name, "arguments": parsed_args}
            if msg.content:
                return _extract_json_fallback(msg.content)
        except Exception:
            # Fallback to structured JSON prompt for OpenAI-compatible servers without tool_choice="required"
            catalog_summary = "\n".join(
                f"- {t['name']}({', '.join(p['name'] + ('' if p.get('required') else '?') for p in t.get('parameters', []))}): {t['description']}"
                for t in tools
            )
            prompt = (
                f"{SYSTEM_PROMPT}\n\nAvailable MCP tools:\n{catalog_summary}\n\n"
                f"Respond ONLY with a JSON object: {{\"tool\": \"<tool_name>\", \"arguments\": {{...}}}}.\n"
                f"Question: {question}"
            )
            fb_kwargs: dict[str, Any] = {
                "model": model,
                "temperature": 0,
                "messages": [{"role": "user", "content": prompt}],
            }
            if base_url and "11434" in base_url and model.startswith("qwen3"):
                fb_kwargs["extra_body"] = {"think": False}
            resp2 = client.chat.completions.create(**fb_kwargs)
            return _extract_json_fallback(resp2.choices[0].message.content or "")
        return {"tool": None, "arguments": {}}

    return select


def make_ollama_selector(
    model: str,
    base_url: str = "http://127.0.0.1:11434",
) -> Callable[[str, list[dict[str, Any]]], dict[str, Any]]:
    """Fast KV-prefix-cached Ollama `/api/chat` JSON-mode tool selector for open models."""
    import urllib.request

    endpoint = f"{base_url.rstrip('/').removesuffix('/v1')}/api/chat"
    cached_prompt: dict[int, str] = {}

    def _build_sys(tools: list[dict[str, Any]]) -> str:
        key = len(tools)
        if key not in cached_prompt:
            lines = []
            for t in tools:
                params = ", ".join(
                    p["name"] + ("" if p.get("required") else "?")
                    for p in t.get("parameters", [])
                )
                lines.append(f"- {t['name']}({params}): {t['description']}")
            cached_prompt[key] = (
                f"{SYSTEM_PROMPT}\n\nAvailable MCP tools:\n"
                + "\n".join(lines)
                + '\n\nReturn ONLY JSON: {"tool": "<tool_name>", "arguments": {<param>: <value>}}'
            )
        return cached_prompt[key]

    def select(question: str, tools: list[dict[str, Any]]) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0, "num_predict": 112},
            "messages": [
                {"role": "system", "content": _build_sys(tools)},
                {"role": "user", "content": question},
            ],
        }
        if model.startswith("qwen3"):
            payload["think"] = False
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=180) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        return _extract_json_fallback(body.get("message", {}).get("content", ""))

    return select


def make_anthropic_selector(
    model: str,
    api_key: str | None = None,
) -> Callable[[str, list[dict[str, Any]]], dict[str, Any]]:
    import anthropic

    client = anthropic.Anthropic(api_key=api_key or os.environ.get("ANTHROPIC_API_KEY"))

    def select(question: str, tools: list[dict[str, Any]]) -> dict[str, Any]:
        anth_tools = [
            {
                "name": t["name"],
                "description": t["description"],
                "input_schema": _to_json_schema(t),
            }
            for t in tools
        ]
        resp = client.messages.create(
            model=model,
            max_tokens=512,
            system=SYSTEM_PROMPT,
            tools=anth_tools,
            tool_choice={"type": "any"},
            messages=[{"role": "user", "content": question}],
        )
        for block in resp.content:
            if getattr(block, "type", None) == "tool_use":
                return {"tool": block.name, "arguments": dict(block.input or {})}
        return {"tool": None, "arguments": {}}

    return select


def run_agent_benchmark(
    scenarios: list[dict[str, Any]],
    catalog: dict[str, Any],
    selector_fn: Callable[..., dict[str, Any]],
    query_fn: Callable[[str, str], tuple[list[dict[str, Any]], float]],
    model_name: str,
    provider: str = "custom",
    tenant: str = "default",
) -> dict[str, Any]:
    """Run all scenarios through an LLM tool selector and score all three metrics."""
    tools_list = catalog["tools"]
    tools_by_name = {t["name"]: t for t in tools_list}
    results: list[dict[str, Any]] = []

    for sc in scenarios:
        sid = sc["id"]
        question = sc["question"]

        t0 = time.time()
        try:
            choice = selector_fn(question, tools_list)
        except Exception as exc:
            choice = {"tool": None, "arguments": {}, "error": str(exc)}
        llm_ms = (time.time() - t0) * 1000.0

        selected_tool = choice.get("tool")
        selected_args = choice.get("arguments") if isinstance(choice.get("arguments"), dict) else {}
        sel_score = score_tool_selection(sid, selected_tool, selected_args)

        rendered_cypher = ""
        exec_error = choice.get("error", "")
        rows: list[dict[str, Any]] = []
        db_ms = 0.0

        if selected_tool in tools_by_name:
            try:
                rendered_cypher = render_tool_cypher(tools_by_name[selected_tool], selected_args)
                rows, db_ms = query_fn(rendered_cypher, tenant)
                if rows and "error" in rows[0]:
                    exec_error = str(rows[0]["error"])
            except Exception as exc:
                exec_error = str(exc)
                rows = [{"error": exec_error}]
        else:
            exec_error = exec_error or f"Unknown or missing tool: {selected_tool}"
            rows = [{"error": exec_error}]

        ans_eval = runner.evaluate_result(sc, rows)

        rec = {
            "id": sid,
            "category": sc["category"],
            "difficulty": sc.get("difficulty", "unknown"),
            "question": question,
            "selected_tool": selected_tool,
            "selected_arguments": selected_args,
            "expected_tool": sel_score["expected_tool"],
            "expected_arguments": sel_score["expected_args"],
            "tool_selection_passed": sel_score["tool_selection_passed"],
            "argument_binding_passed": sel_score["argument_binding_passed"],
            "answer_passed": ans_eval["passed"],
            "rendered_cypher": rendered_cypher,
            "row_count": 0 if (rows and "error" in rows[0]) else len(rows),
            "execution_error": exec_error,
            "reason": ans_eval.get("reason", ""),
            "missing": ans_eval.get("missing", []),
            "llm_latency_ms": round(llm_ms, 2),
            "db_latency_ms": round(db_ms, 2),
        }
        results.append(rec)

        t_tag = "T:OK" if rec["tool_selection_passed"] else "T:ERR"
        a_tag = "A:OK" if rec["argument_binding_passed"] else "A:ERR"
        e_tag = "PASS" if rec["answer_passed"] else "FAIL"
        print(
            f"  [{e_tag} | {t_tag} {a_tag}] {sid} -> {selected_tool}({selected_args}) "
            f"[llm={llm_ms:.0f}ms db={db_ms:.0f}ms]"
        )

    total = len(results)
    tool_ok = sum(1 for r in results if r["tool_selection_passed"])
    arg_ok = sum(1 for r in results if r["argument_binding_passed"])
    ans_ok = sum(1 for r in results if r["answer_passed"])
    exec_errs = sum(1 for r in results if r["execution_error"])
    avg_llm = sum(r["llm_latency_ms"] for r in results) / total if total else 0.0
    avg_db = sum(r["db_latency_ms"] for r in results) / total if total else 0.0

    summary = {
        "total": total,
        "tool_selection_passed": tool_ok,
        "tool_selection_accuracy_pct": round(100.0 * tool_ok / total, 1) if total else 0.0,
        "argument_binding_passed": arg_ok,
        "argument_binding_accuracy_pct": round(100.0 * arg_ok / total, 1) if total else 0.0,
        "answer_passed": ans_ok,
        "end_to_end_answer_accuracy_pct": round(100.0 * ans_ok / total, 1) if total else 0.0,
        "schema_or_exec_errors": exec_errs,
        "avg_llm_latency_ms": round(avg_llm, 1),
        "avg_db_latency_ms": round(avg_db, 1),
    }

    print(
        f"\nModel: {model_name} ({provider}) | Catalog v{catalog['catalog_version']}\n"
        f"  Tool selection:   {tool_ok}/{total} ({summary['tool_selection_accuracy_pct']:.1f}%)\n"
        f"  Argument binding: {arg_ok}/{total} ({summary['argument_binding_accuracy_pct']:.1f}%)\n"
        f"  End-to-end ans:   {ans_ok}/{total} ({summary['end_to_end_answer_accuracy_pct']:.1f}%)\n"
        f"  Exec errors:      {exec_errs}/{total}\n"
    )

    return {
        "model": model_name,
        "provider": provider,
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "tool_catalog": catalog.get("catalog_name", "biomedqa-3kg-mcp-tools"),
        "tool_catalog_version": catalog["catalog_version"],
        "summary": summary,
        "results": results,
    }


def save_agent_run(output_path: Path, run_record: dict[str, Any], append: bool = True) -> None:
    if append and output_path.is_file():
        payload = json.loads(output_path.read_text(encoding="utf-8"))
    else:
        payload = {
            "benchmark": "BiomedQA-40 Agent MCP Tool Selection",
            "tool_catalog": run_record["tool_catalog"],
            "tool_catalog_version": run_record["tool_catalog_version"],
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "runs": [],
        }
    payload["tool_catalog_version"] = run_record["tool_catalog_version"]
    payload["generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    # Replace existing run for the same model+provider if re-run, else append
    payload["runs"] = [
        r
        for r in payload.get("runs", [])
        if not (r.get("model") == run_record["model"] and r.get("provider") == run_record["provider"])
    ] + [run_record]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="BiomedQA agent MCP tool-selection runner")
    parser.add_argument("--url", default="http://localhost:8080", help="Samyama server URL")
    parser.add_argument("--tenant", default="default", help="Graph tenant")
    parser.add_argument("--category", default=None, help="Optional single scenario category")
    parser.add_argument(
        "--provider",
        choices=["openai", "anthropic", "ollama"],
        default="openai",
        help="LLM provider ('openai', 'anthropic', or 'ollama' for local open-weight models)",
    )
    parser.add_argument("--model", default="gpt-4o", help="Model identifier (e.g. gpt-4o, qwen3:8b)")
    parser.add_argument(
        "--base-url",
        default=None,
        help="Optional OpenAI-compatible base URL (e.g. http://127.0.0.1:11434/v1 for Ollama)",
    )
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG_PATH, help="MCP tool catalog JSON")
    parser.add_argument("--output", type=Path, default=None, help="Results JSON file")
    parser.add_argument("--no-append", action="store_true", help="Overwrite output JSON instead of appending")
    parser.add_argument("--dry-run", action="store_true", help="Validate tool catalog and oracle only")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    catalog = load_tool_catalog(args.catalog)
    scenarios = runner.load_scenarios(args.category)
    print(
        f"Loaded {len(scenarios)} scenarios and {len(catalog['tools'])} MCP tools "
        f"(catalog v{catalog['catalog_version']})"
    )

    if args.dry_run:
        tools_by_name = {t["name"]: t for t in catalog["tools"]}
        for sc in scenarios:
            gt = SCENARIO_TOOL_ORACLE[sc["id"]]
            cypher = render_tool_cypher(tools_by_name[gt["tool"]], gt["args"])
            print(f"  {sc['id']}: {gt['tool']}({gt['args']}) -> {cypher[:65]}...")
        print("Dry-run validation succeeded.")
        return 0

    if args.provider == "anthropic":
        selector = make_anthropic_selector(model=args.model)
    elif args.provider == "ollama":
        selector = make_ollama_selector(
            model=args.model, base_url=args.base_url or "http://127.0.0.1:11434"
        )
    else:
        selector = make_openai_selector(model=args.model, base_url=args.base_url)

    query_fn = lambda cypher, tenant: runner.run_cypher(args.url, cypher, tenant)
    run_record = run_agent_benchmark(
        scenarios=scenarios,
        catalog=catalog,
        selector_fn=selector,
        query_fn=query_fn,
        model_name=args.model,
        provider=args.provider if not args.base_url else f"{args.provider}-compatible",
        tenant=args.tenant,
    )

    if args.output:
        save_agent_run(args.output, run_record, append=not args.no_append)
        print(f"Saved agent benchmark run to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
