"""Unit tests for BiomedQA README claim honesty and scored LLM MCP tool-selection harness (#9)."""

from __future__ import annotations

import json
from pathlib import Path
import pytest

import runner
import agent_runner


REPO_ROOT = Path(__file__).resolve().parents[1]
README_PATH = REPO_ROOT / "README.md"
CATALOG_PATH = REPO_ROOT / "tools" / "biomedqa_mcp_catalog.json"
RESULTS_PATH = REPO_ROOT / "results" / "agent_tool_selection_v1.json"


def test_readme_honestly_distinguishes_template_coverage_from_agent_tool_selection():
    readme = README_PATH.read_text(encoding="utf-8")

    # Old misleading sentence under the 39/40 MCP Tools section must be gone
    assert "The LLM selects which tool to call and provides arguments." not in readme

    # Must clearly explain that 39/40 runs pre-written queries with no LLM tool selection
    assert "pre-written" in readme.lower() or "pre-authored" in readme.lower()
    assert "no llm" in readme.lower() or "without an llm" in readme.lower()

    # Must link the scored agent tool-selection harness & results next to the 98% / 85% / 75% rows
    assert "agent_runner.py" in readme
    assert "agent_tool_selection_v1.json" in readme
    assert "34/40 (85%)" in readme
    assert "30/40 (75%)" in readme
    assert "39/40 (98%)" in readme


def test_tool_catalog_covers_all_40_scenarios_with_safe_cypher_rendering():
    catalog = agent_runner.load_tool_catalog(CATALOG_PATH)
    assert catalog["catalog_version"] == "1.0.0"
    tools = {t["name"]: t for t in catalog["tools"]}
    # Realistic 3-KG catalog including distractor tools (>= 25 tools)
    assert len(tools) >= 25

    scenarios = runner.load_scenarios()
    assert len(scenarios) == 40

    for sc in scenarios:
        sid = sc["id"]
        assert sid in agent_runner.SCENARIO_TOOL_ORACLE, f"Missing tool oracle for {sid}"
        gt = agent_runner.SCENARIO_TOOL_ORACLE[sid]
        primary_tool = gt["tool"]
        assert primary_tool in tools, f"Unknown primary tool {primary_tool} for {sid}"
        cypher = agent_runner.render_tool_cypher(tools[primary_tool], gt["args"])
        assert "MATCH" in cypher and "RETURN" in cypher
        assert "{" not in cypher or "name:" in cypher or "uniprot_id:" in cypher or "gene_name:" in cypher or "nct_id:" in cypher

    # Verify single-quote escaping prevents Cypher string injection
    escaped_cypher = agent_runner.render_tool_cypher(
        tools["drug_interactions"], {"drug_name": "St. John's Wort"}
    )
    assert "St. John\\'s Wort" in escaped_cypher


def test_tool_and_argument_scoring_handles_symmetric_pairs_and_mismatches():
    # Exact match
    s1 = agent_runner.score_tool_selection(
        "di_001", "drug_interactions", {"drug_name": "Acetylsalicylic acid"}
    )
    assert s1["tool_selection_passed"] is True
    assert s1["argument_binding_passed"] is True

    # Symmetric two-drug swap on interaction_checker (di_004)
    s2 = agent_runner.score_tool_selection(
        "di_004",
        "interaction_checker",
        {"drug1": "Acetylsalicylic acid", "drug2": "Indomethacin"},
    )
    assert s2["tool_selection_passed"] is True
    assert s2["argument_binding_passed"] is True

    # Symmetric two-protein swap on shared_pathways (pw_004)
    s3 = agent_runner.score_tool_selection(
        "pw_004",
        "shared_pathways",
        {"uniprot1": "P38398", "uniprot2": "P04637"},
    )
    assert s3["tool_selection_passed"] is True
    assert s3["argument_binding_passed"] is True

    # Right tool, wrong argument
    s4 = agent_runner.score_tool_selection(
        "di_002", "drug_interactions", {"drug_name": "Warfarin"}
    )
    assert s4["tool_selection_passed"] is True
    assert s4["argument_binding_passed"] is False

    # Wrong tool
    s5 = agent_runner.score_tool_selection(
        "di_002", "drug_side_effects", {"drug_name": "Metformin"}
    )
    assert s5["tool_selection_passed"] is False
    assert s5["argument_binding_passed"] is False


def test_offline_mock_agent_harness_scores_all_three_metrics():
    scenarios = runner.load_scenarios()
    catalog = agent_runner.load_tool_catalog(CATALOG_PATH)

    def mock_selector(question: str, tools: list[dict], scenario_id: str = "") -> dict:
        # Deliberately miss 1 tool selection (di_001) and 1 argument binding (di_002)
        if "Acetylsalicylic acid interact with" in question:
            return {"tool": "drug_side_effects", "arguments": {"drug_name": "Acetylsalicylic acid"}}
        if "Metformin target and what are the interaction types" in question:
            return {"tool": "drug_interactions", "arguments": {"drug_name": "Warfarin"}}
        # All other 38 questions pick the oracle tool + args
        for sc in scenarios:
            if sc["question"] == question:
                gt = agent_runner.SCENARIO_TOOL_ORACLE[sc["id"]]
                return {"tool": gt["tool"], "arguments": dict(gt["args"])}
        raise AssertionError(f"Unmatched question: {question}")

    def mock_executor(cypher: str, tenant: str = "default") -> tuple[list[dict], float]:
        # Simulate pr_004 empty result (Metformin + Warfarin share 0 gene targets),
        # wrong rows for the two injected errors, and matching rows for the remaining 37
        if "Metformin" in cypher and "Warfarin" in cypher and "INTERACTS_WITH_GENE" in cypher:
            return [], 5.0
        if (
            "HAS_SIDE_EFFECT" in cypher
            and "Acetylsalicylic acid" in cypher
            and "WITH DISTINCT se" not in cypher
        ):
            # Return side effects (passes se_001, fails di_001 which expects PTGS2)
            return [{"side_effect": "Anaemia"}, {"side_effect": "Asthma"}], 4.0
        if "Drug" in cypher and "Warfarin" in cypher and "INTERACTS_WITH_GENE" in cypher:
            # Return VKORC1 (passes di_007 non-empty, fails di_002 which expects PPARG)
            return [{"gene": "VKORC1", "interaction_type": "inhibitor"}], 4.0
        # Return synthetic rows containing all scenario expected tokens
        return [
            {
                "val": "PTGS2 PPARG Acetylsalicylic acid Acetaminophen Dizziness Diabetes mellitus "
                "Apoptosis NCT00835861 Breast Cancer Anaemia PTGS1 CYP2D6"
            }
        ], 4.0

    report = agent_runner.run_agent_benchmark(
        scenarios=scenarios,
        catalog=catalog,
        selector_fn=mock_selector,
        query_fn=mock_executor,
        model_name="mock-agent-v1",
    )

    summary = report["summary"]
    assert summary["total"] == 40
    assert summary["tool_selection_passed"] == 39  # only di_001 wrong tool
    assert summary["argument_binding_passed"] == 38  # di_001 wrong tool, di_002 wrong arg
    assert summary["answer_passed"] == 37  # 38 minus pr_004 correct-empty

    # Runner CLI also exposes --mode {template,agent}
    parser = runner.build_arg_parser()
    parsed = parser.parse_args(["--mode", "agent", "--dry-run"])
    assert parsed.mode == "agent"


def test_committed_agent_results_artifact_has_metadata_and_three_metrics():
    assert RESULTS_PATH.is_file(), f"Missing committed agent results artifact: {RESULTS_PATH}"
    payload = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    assert "tool_catalog_version" in payload
    assert "generated_at" in payload
    assert len(payload.get("runs", [])) >= 2

    for run in payload["runs"]:
        assert run.get("model")
        assert run.get("date")
        assert run.get("tool_catalog_version") == payload["tool_catalog_version"]
        s = run["summary"]
        assert s["total"] == 40
        assert 0 <= s["tool_selection_passed"] <= 40
        assert 0 <= s["argument_binding_passed"] <= 40
        assert 0 <= s["answer_passed"] <= 40
        assert len(run["results"]) == 40
