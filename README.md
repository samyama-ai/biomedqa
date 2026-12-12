# BiomedQA Benchmark

40 pharmacology questions over three independently built biomedical knowledge graphs, merged into a single store, designed to evaluate AI agent approaches for domain-specific data access.

> Part of the **Samyama** ecosystem — exercises three biomedical KGs via the graph engine at [samyama-ai/samyama-graph](https://github.com/samyama-ai/samyama-graph).
> Benchmark framework + ground-truth set; the underlying KG data lives in [pubmed-kg](https://github.com/samyama-ai/pubmed-kg), [clinicaltrials-kg](https://github.com/samyama-ai/clinicaltrials-kg), and [druginteractions-kg](https://github.com/samyama-ai/druginteractions-kg).

## Key Results

| Approach | Accuracy | Avg Latency | How |
|----------|----------|-------------|-----|
| **MCP tools (pre-written queries)** | **39/40 (98%)** | **920ms** | Pre-authored Cypher templates (`runner.py`), deterministic, no LLM |
| **Agent MCP tool selection (`qwen3:8b` / `qwen3:4b`)** | **39/40 (98%)** | **~50ms DB** (+4.8–7.1s CPU LLM) | LLM picks from 31 typed MCP tools & binds args ([`agent_tool_selection_v1.json`](results/agent_tool_selection_v1.json)) |
| **Agent MCP tool selection (`gemma3:4b`)** | **37/40 (93%)** | **~49ms DB** (+3.9s CPU LLM) | LLM picks from 31 typed MCP tools & binds args ([`agent_tool_selection_v1.json`](results/agent_tool_selection_v1.json)) |
| Text-to-Cypher (NLQ) | 34/40 (85%) | 1,846ms | Schema-aware NLQ endpoint (GPT-4o) |
| GPT-4o standalone | 30/40 (75%) | 2,805ms | Answers from training data, no database |

### Agent MCP Tool-Selection Breakdown ([`results/agent_tool_selection_v1.json`](results/agent_tool_selection_v1.json))

Measured with [`agent_runner.py`](agent_runner.py) (`runner.py --mode agent`) over the 31-tool 3-KG catalog ([`tools/biomedqa_mcp_catalog.json`](tools/biomedqa_mcp_catalog.json), `v1.0.0`), scored with `runner.evaluate_result()`:

| Model | Tool-Selection Accuracy | Argument-Binding Accuracy | End-to-End Answer Accuracy | Notes |
|-------|------------------------:|--------------------------:|---------------------------:|-------|
| Oracle template ceiling (`runner.py`) | — (no LLM) | — (no LLM) | **39/40 (97.5%)** | Upper bound when the right template & params are run (`pr_004` is a true empty set) |
| `qwen3:8b` (open-weight, 8B) | **40/40 (100.0%)** | **40/40 (100.0%)** | **39/40 (97.5%)** | Matches the deterministic template ceiling with zero schema or parameter errors |
| `qwen3:4b` (open-weight, 4B) | **40/40 (100.0%)** | **40/40 (100.0%)** | **39/40 (97.5%)** | Matches the deterministic template ceiling at 4B scale |
| `gemma3:4b` (open-weight, 4B) | **39/40 (97.5%)** | **37/40 (92.5%)** | **37/40 (92.5%)** | 1 neighbor-tool pick (`gene_drug_landscape` vs `gene_drugs` on `di_006`, answer still valid) + 2 omitted `drug_name` args caught by typed validation |

### Error Categorization

| Result Category | MCP | Text-to-Cypher | Standalone |
|----------------|-----|----------------|-----------|
| Correct answer | 39 | 34 | 30 |
| Correct empty (no data exists) | 1 | 1 | 0 |
| Schema mismatch | 0 | 3 | — |
| Data mismatch (exact vs CONTAINS) | 0 | 1 | — |
| Inline property variable | 0 | 1 | — |
| Hallucinated answer | — | — | 5 |
| Missing precision | — | — | 5 |

**Key finding:** MCP tools have **zero schema errors** — the Cypher templates are authored against the actual schema. Text-to-Cypher fails on cross-KG joins and schema hallucinations. GPT-4o standalone fails on precision-requiring questions.

## Knowledge Graphs Required

| KG | Nodes | Edges | Sources | Snapshot |
|----|------:|------:|---------|----------|
| Pathways | 118,686 | 834,785 | Reactome, STRING, GO, WikiPathways, UniProt | [kg-snapshots-v3](https://github.com/samyama-ai/samyama-graph/releases/tag/kg-snapshots-v3) |
| Drug Interactions | 32,726 | 191,970 | DrugBank CC0, DGIdb, SIDER | [kg-snapshots-v4](https://github.com/samyama-ai/samyama-graph/releases/tag/kg-snapshots-v4) |
| Clinical Trials | 7,774,446 | 26,973,997 | ClinicalTrials.gov, MeSH, RxNorm, OpenFDA, PubMed | [kg-snapshots-v1](https://github.com/samyama-ai/samyama-graph/releases/tag/kg-snapshots-v1) |

## Question Categories (40 total)

| Category | Count | KGs Used | Difficulty |
|----------|------:|----------|-----------|
| Drug interactions | 8 | Drug Interactions | Easy-Medium |
| Side effect lookup | 6 | Drug Interactions | Easy-Hard |
| Pathway membership | 6 | Pathways | Easy-Medium |
| Cross-KG joins | 8 | Drug Int. + Pathways + Clinical Trials | Hard |
| Polypharmacy risk | 4 | Drug Interactions | Medium |
| Drug classification | 4 | Drug Interactions | Easy-Medium |
| Adverse event analysis | 4 | Drug Interactions | Easy-Hard |

### Per-Category Results (MCP tools)

| Category | Pass/Total | Avg Latency |
|----------|-----------|-------------|
| Drug interactions | 8/8 (100%) | 93ms |
| Side effects | 6/6 (100%) | 692ms |
| Pathway membership | 6/6 (100%) | 792ms |
| Cross-KG joins | 8/8 (100%) | 2,199ms |
| Drug classification | 4/4 (100%) | 98ms |
| Adverse events | 4/4 (100%) | 1,049ms |
| Polypharmacy risk | 3/4 (75%) | 158ms |
| **Total** | **39/40 (98%)** | **920ms** |

## Quick Start

```bash
# 1. Start Samyama Graph (v0.6.1+)
# Download from https://github.com/samyama-ai/samyama-graph

# 2. Load all 3 KG snapshots
curl -X POST -F "file=@pathways.sgsnap" http://localhost:8080/api/snapshot/import
curl -X POST -F "file=@druginteractions.sgsnap" http://localhost:8080/api/snapshot/import
curl -X POST -F "file=@clinical-trials.sgsnap" http://localhost:8080/api/snapshot/import

# 3. Validate scenarios (no server needed)
pip install requests
python runner.py --dry-run

# 4. Run deterministic pre-written MCP template benchmark (no LLM)
python runner.py --url http://localhost:8080

# 5. Run end-to-end LLM MCP tool-selection benchmark (OpenAI, Anthropic, or local Ollama)
OPENAI_API_KEY=sk-... python agent_runner.py --url http://localhost:8080 --provider openai --model gpt-4o --output results/agent_tool_selection_v1.json
python agent_runner.py --url http://localhost:8080 --provider ollama --model qwen3:8b --output results/agent_tool_selection_v1.json

# 6. Run text-to-Cypher and standalone baselines (requires OpenAI API key + NLQ-configured tenant)
# See PLAYBOOK.md for tenant setup with schema-aware NLQ config
OPENAI_API_KEY=sk-... python baseline_runner.py --url http://localhost:8080 --tenant biomedqa
```

## Evaluation Approaches

### MCP Tools — Pre-Written Template Ceiling (39/40, 98% accuracy)
`runner.py` (`--mode template`) executes a pre-written typed Cypher query (template plus bound parameters) for each question with **no LLM selecting tools**. The `39/40` (`97.5%`, rounded to `98%`) score therefore measures **answer coverage when the right typed tool is called** (zero schema errors by construction; the single non-pass, `pr_004`, is a true empty set where Metformin and Warfarin share zero gene targets).

### Agent MCP Tool Selection (`agent_runner.py` / `runner.py --mode agent`)
An LLM receives the 31-tool MCP catalog across the three biomedical KGs ([`tools/biomedqa_mcp_catalog.json`](tools/biomedqa_mcp_catalog.json)) and must choose the tool and bind typed arguments for each of the 40 questions. `agent_runner.py` scores **tool-selection accuracy**, **argument-binding accuracy**, and **end-to-end answer accuracy** (using `runner.evaluate_result()`). On the live 3-KG store, `qwen3:8b` and `qwen3:4b` achieve `40/40` tool selection, `40/40` argument binding, and `39/40` (`97.5%`) end-to-end answer accuracy; `gemma3:4b` achieves `39/40` tool selection, `37/40` argument binding, and `37/40` (`92.5%`) end-to-end accuracy, with typed parameter validation catching missing arguments before execution ([`results/agent_tool_selection_v1.json`](results/agent_tool_selection_v1.json)).

### Text-to-Cypher via NLQ (85% accuracy)
Samyama's built-in NLQ endpoint with per-tenant schema-aware system prompt (full schema with edge directions, property types, few-shot examples). GPT-4o generates Cypher server-side. Fails on cross-KG joins (schema hallucination) and exact-vs-CONTAINS matching.

### GPT-4o Standalone (75% accuracy)
GPT-4o answers from training data without database access. Strong on general pharmacology knowledge but fails on precise identifiers (DrugBank IDs), exact counts, and shared-target queries.

## Cross-KG Joins

The benchmark includes 8 queries that join across knowledge graphs using WHERE-based property bridges.

> **Not federation.** The three KGs are built, versioned and licensed independently and any
> subset can be loaded on its own — but they are **imported into one store**, where shared
> properties merge them on load with no alignment step. There is no query-time federation:
> no remote endpoints, no mediator, no distributed planner. These are ordinary joins over a
> merged graph, and the interesting property is that the merge is automatic while the
> sources stay independent.
>
> The scenario file, the `category` field and the `--category` value are still named
> `cross_kg_federation`. That name is **historical and deliberately unchanged**: results
> under it are already published, and renaming it would silently break comparison with them.

```cypher
-- Drug Interactions → Pathways: drug targets → biological pathways
MATCH (d:Drug {name: 'Metformin'})-[:INTERACTS_WITH_GENE]->(g:Gene)
MATCH (p:Protein)-[:PARTICIPATES_IN]->(pw:Pathway)
WHERE p.name = g.gene_name
RETURN g.gene_name, pw.name

-- Drug Interactions → Clinical Trials: drug → clinical trials testing it
MATCH (d:Drug {name: 'Warfarin'})
MATCH (i:Intervention)<-[:TESTS]-(ct:ClinicalTrial)
WHERE i.name = d.name
RETURN ct.nct_id, ct.phase

-- Clinical Trials: breast cancer trial landscape
MATCH (ct:ClinicalTrial)-[:STUDIES]->(c:Condition)
WHERE c.name CONTAINS 'Breast'
RETURN c.name, count(ct) AS trials ORDER BY trials DESC

-- 3-KG chain: diabetes drugs → gene targets → pathways
MATCH (d:Drug)-[:HAS_INDICATION]->(ind:Indication)
WHERE ind.name CONTAINS 'Diabetes'
MATCH (d)-[:INTERACTS_WITH_GENE]->(g:Gene)
WITH DISTINCT g.gene_name AS gene LIMIT 20
MATCH (p:Protein)-[:PARTICIPATES_IN]->(pw:Pathway)
WHERE p.name = gene
RETURN gene, pw.name
```

## Scenario Format

```json
{
  "id": "xkg_002",
  "category": "cross_kg_federation",
  "question": "What biological pathways do Metformin's gene targets participate in?",
  "expected_tools": ["drug_interactions", "protein_pathways"],
  "cypher": "MATCH (d:Drug {name: 'Metformin'})-[:INTERACTS_WITH_GENE]->(g:Gene) MATCH (p:Protein)-[:PARTICIPATES_IN]->(pw:Pathway) WHERE p.name = g.gene_name RETURN g.gene_name, pw.name LIMIT 5",
  "expected_output_contains": [],
  "kgs_required": ["druginteractions", "pathways"],
  "difficulty": "hard"
}
```

## FAQ

### Why does GPT-4o standalone (75%) outperform text-to-Cypher in some categories?

These are fundamentally different tasks. GPT-4o standalone answers from **training data memory** — it knows pharmacology. Text-to-Cypher generates **Cypher queries** that must be syntactically and semantically correct against a 19-label, 12-edge-type schema across 3 KGs. With a schema-aware NLQ endpoint (full schema in system prompt + few-shot examples), text-to-Cypher reaches 85% — but still fails on cross-KG joins where it hallucinates non-existent edge traversals.

### Could text-to-Cypher improve further?

Yes. The Remote Planet demo (single KG, 10 labels) achieved 100% NLQ accuracy with iterative prompt engineering. But the BiomedQA schema is 3x more complex (19 labels, 12 edge types, 3 merged KGs), making text-to-Cypher fundamentally harder. MCP tools eliminate the schema complexity problem entirely.

### How do smaller or open-weight LLMs perform when selecting MCP tools?

In `agent_runner.py`, open-weight 4B–8B models (`qwen3:8b`, `qwen3:4b`, `gemma3:4b`) reach `92.5%–97.5%` end-to-end accuracy (`37/40` to `39/40`) over the 31-tool catalog — outperforming GPT-4o writing free-form schema-aware Cypher (`34/40`, `85%`) and standalone GPT-4o (`30/40`, `75%`). Replacing free-form multi-graph Cypher generation with typed tool selection shifts residual errors from silent schema hallucinations to explicit parameter-binding validation.

## Papers

This benchmark is used in:
- **[arXiv:2603.15080](https://arxiv.org/abs/2603.15080)** — *Open Biomedical Knowledge Graphs at Scale: Construction, Federation, and AI Agent Access with Samyama Graph Database*
- **ACM IKDD CODS 2026 (AI for Biology Track, non-archival flash talk & poster)** — *Typed Knowledge-Graph Tools Give LLM Agents Reliable Access to Merged Biomedical Knowledge Graphs*

## Beyond the benchmark: a 328.2M-node corpus

BiomedQA runs on the three KGs above. Every number in the 40-question evaluation — including the
98 / 85 / 75 result — was measured on that three-graph setup.

The same merge-on-load approach has been scaled to **twenty-three KGs plus two synthetic
patient cohorts** (`295k` Synthea OMOP patients), adding the **[Single-Cell Perturbation KG (`cell-kg`)](https://github.com/samyama-ai/cell-kg)** (`1,811` nodes = `1,772` `public-primary` biology nodes + `39` `CellGemma E4B` `_generated=true` runs; `8,916` edges = `8,622` + `294`; 55-d HNSW cell-state embeddings; OBO Cell Ontology & NCI CTCAE v5.0 hierarchies) alongside **Sort-Gated Scoped-Identifier Alignment (`SGAF`)** and public-domain **Rosetta `SSSOM` concordances** (`HGNC`, `UniChem`, `MONDO-HPO`). Both the 216-query oracle workload (`scenarios/federation_216q/`) and the full Run 10 benchmark outputs (`results/federation-216q-328M-2026-12-05-run10-v1.18.0.{csv,log}`, `results/paper4_numbers.json`) are included in this repository alongside the earlier Run 5/6 baselines:

| Metric | 3-KG BiomedQA Setup | 22-KG + 2-Cohort (`2026-10-30`, Run 6) | 23-KG + 2-Cohort (`2026-12-05`, Run 10) |
|---|---:|---:|---:|
| Knowledge graphs | 3 | 22 (+2 Synthea cohorts) | **23 (+2 Synthea cohorts, incl. `cell-kg`)** |
| Nodes | 7.9M | 328,130,296 | **328,154,929** |
| Edges | 28M | 1,441,425,733 (`1,442,173,238` w/ study refs) | **1,441,890,594** (`1,441,100,570` snap + `747,505` refs + `42,519` MeSH `IS_A`) |
| Cross-source domain-KG merges | — | 132,954 (`55.8%` of `235,373` SGAF ceiling) | **224,619 (`95.4%` CRR, `+68.9%`)** + `284,823` Rosetta bridges |
| Peak resident memory | 33 GB | 366.5 GB (`254 B/edge`) | **349.9 GiB / 366.9 GB** (`260.6 B/edge`, `v1.18.0` `ColdString`) |
| Load time | ~3 min | 38m 16s (`2,296.3 s`) | **88m 59s (`5,338.9 s`, w/ 140.7M-node `ColdString` zstd compaction)** |
| Frozen 81-query suite | — | 62 non-empty (+17 data-gap) | **80 / 81 pass (`98.8%`, `79` non-empty)** |
| Expanded oracle suite | — | 200 / 200 pass (200q) | **215 / 216 pass (`99.5%`, `0` empty; `16/16` single-cell `SC01..SC16`)** |

Measured `2026-12-05` on `samyama-graph` OSS `v1.18.0` (`7d365a62`), AWS `r7i.24xlarge` (96 vCPU / 768 GiB RAM).
Across the 216-query oracle suite (`scenarios/federation_216q/expected_rows.yaml`, spanning 15 query sets),
**215 of 216 queries pass (`99.5%`, `0` empty, `0` `fail_count`)** — with the lone error being a protective `RowBudgetExceeded` guard (`OM07`, `10.2 s` on a legacy unmerged `WHERE t.symbol = g.symbol` value join after `:Target:Gene` promotion) — and **all 16 single-cell-to-clinical federation queries (`SC01..SC16`) pass (`100%`)**, including ClinVar pathogenic variant genes to baseline single-cell states (`SC01`, `248.1 ms`), `CellGemma E4B` `_generated=true` perturbations linked to `184` active clinical trials (`SC02`, `117.4 ms`), paired solid-tumor vs. healthy `RPE1` selectivity (`SC08`, `0.3 ms`), OBO Cell Ontology `IS_A*0..5` roll-ups (`SC10`, `5.1 ms`), and 55-d HNSW state-vector similarity (`SC13`, `0.2 ms`).

**Sort-Gated Scoped-Identifier Alignment (`SGAF`) & Rosetta concordances.** Offline evaluation across all domain snapshots establishes a multi-source duplicate ceiling of **235,373 entities** (excluding UMLS atom crosswalks). Moving from global flat keys (`132,954` merges, `55.8%` True Co-Reference Recall) to per-snapshot label-scoped CURIE normalization, secondary labels (`Compound:Drug`, `Target:Gene`), `SIDER` MedDRA `"PT"/"LLT"` display-name repair (`5,868` side effects), and public-domain `SSSOM` concordances (`HGNC`, `UniChem`, `MONDO-HPO`) lifts cross-source domain-KG merges to **224,619 (`95.4%` CRR)** — including `1,641 / 1,811` (`90.6%`) of `cell-kg` nodes (`623/623` `Gene`, `340/349` `Drug`, `249/249` `Pathway`, `220/220` `GOTerm`, `209/242` `Disease`) — with **zero** conflicting-ID refusals and **zero** orthologous UniProt protein collapses (`569,099` distinct proteins retained vs. `475,090` collapsed when non-canonical `gene_name` is passed globally, `samyama-graph #1808`).

**Patient records are Synthea-generated** — 295k synthetic patients in OMOP CDM (`omop-180k` + `omop-115k`) — so
EMR-to-trial-to-omics joins can be published and rerun without PHI. The FAERS
adverse-event reports beside them are real; the two are not interchangeable.

## Local Air-Gapped SLM Text-to-Cypher (`Shoonya` on Samyama Graph Enterprise)

To test how zero-prompt, air-gapped in-database / sidecar small language models (`Shoonya-Cypher-1.3B-v2.6` and `Shoonya-Cypher-350M-v1.7`, `100%` Apache-2.0) behave as biomedical schemas scale from `3` KGs (`20` labels) to `4` KGs + Rosetta `SGAF` (`24` labels, adding `cell-kg`) and the full `23`-KG + `2`-cohort federated schema (`75+` labels), we extended `baseline_runner.py` (`--mode sge-nlq --suite {biomedqa40,cell16,all56}`) and added 16 single-cell NLQ scenarios (`scenarios/single_cell_perturbation.json`). Full run logs are committed in `results/shoonya_sge_2026_12_05/`:

| Engine / Schema Regime | Suite | Legacy Pass | Strict Oracle Pass | `HTTP 422` Abstain | Syntax / Exec Errors | `p50` Latency |
|---|---|---:|---:|---:|---:|---:|
| **Typed MCP Tools (`GPT-4o`)** — `3-KG` | `BiomedQA-40` | **`39/40` (`97.5%`)** | **`39/40` (`97.5%`)** | `0` | **`0/40` (`0.0%`)** | `920 ms` |
| **Schema-Aware Text-to-Cypher (`GPT-4o`, 60-line prompt)** — `3-KG` | `BiomedQA-40` | `34/40` (`85.0%`) | `35/40` (`87.5%`, `pr_004` `0`-row) | `0` | `2/40` syntax/topo | `1,846 ms` |
| **`Shoonya-1.3B-v2.6` (`POST /api/nlq`, Steiner-6)** — `3-KG` (`20` labels) | `BiomedQA-40` | `15/40` (`37.5%`) | `9/40` (`22.5%`) | `0/40` | **`0/40` (`0.0%`)** | `3,978 ms` |
| **`Shoonya-350M-v1.7` (`POST /api/nlq`, Steiner-6)** — `3-KG` (`20` labels) | `BiomedQA-40` | `11/40` (`27.5%`) | `4/40` (`10.0%`) | `2/40` | **`0/40` (`0.0%`)** | `2,469 ms` |
| **`Shoonya-1.3B-v2.6` (Steiner-6)** — `4-KG + Rosetta SGAF` (`24` labels) | `BiomedQA-40` / `Cell-16` | `8/40` (`20.0%`) / `3/16` (`18.8%`) | `3/40` (`7.5%`) / `1/16` (`6.2%`) | `2/40` / `0/16` | **`0/56` (`0.0%`)** | `3,914 ms` |
| **`Shoonya-1.3B / 350M` (Unpruned `max_labels=0`)** — `23-KG` (`75+` labels, `12.4K` tok) | `All-56` | `0/56` (`0.0%`) | `0/56` (`0.0%`) | **`56/56` (`100%`)** | **`0/56` (`0.0%`)** | `268–2,085 ms` |
| **`Shoonya-1.3B-v2.6` (Naive-14 `max_labels=14`)** — `23-KG` (`75+` labels, `2.7K` tok) | `All-56` | `3/56` (`5.4%`) | `3/56` (`5.4%`) | `37/56` | **`0/56` (`0.0%`)** | `11,668 ms` |
| **`Shoonya-1.3B-v2.6` (Steiner-6 `max_labels=6`)** — `23-KG` (`75+` labels, `~790` tok) | `BiomedQA-40` / `Cell-16` | `9/40` (`22.5%`) / `3/16` (`18.8%`) | `8/40` (`20.0%`) / `1/16` (`6.2%`) | `1/40` / `1/16` | **`0/56` (`0.0%`)** | `3,333 ms` |
| **`Shoonya-350M-v1.7` (Steiner-6 `max_labels=6`)** — `23-KG` (`75+` labels, `~790` tok) | `BiomedQA-40` | `10/40` (`25.0%`) | `5/40` (`12.5%`) | `4/40` | **`0/40` (`0.0%`)** | `2,822 ms` |
| **`Shoonya-350M-v1.7` (Relevance + Index-Grounded `v6.3`)** — `3-KG` (`20` labels) | `BiomedQA-40` | **`21/40` (`52.5%`)** | **`15/40` (`37.5%`, `3.75x`)** | `0/40` | **`0/40` (`0.0%`)** | `2,422 ms` |
| **`Shoonya-1.3B-v2.6` (Relevance + Index-Grounded `v6.3`)** — `3-KG` (`20` labels) | `BiomedQA-40` | **`17/40` (`42.5%`)** | **`12/40` (`30.0%`)** | `0/40` | **`0/40` (`0.0%`)** | `4,132 ms` |
| **`Shoonya-1.3B-v2.6` (Relevance + Index-Grounded `v6.3`)** — `4-KG + Rosetta SGAF` (`26` labels) | `BiomedQA-40` | **`17/40` (`42.5%`)** | **`7/40` (`17.5%`, `2.33x`)** | `0/40` | **`0/40` (`0.0%`)** | `4,015 ms` |
| **`Shoonya-350M-v1.7` (Relevance + Index-Grounded `v6.3`)** — `23-KG` (`85` labels, `653` tok) | `BiomedQA-40` | **`14/40` (`35.0%`)** | **`8/40` (`20.0%`)** | `1/40` | `1/40` | `2,690 ms` |
| **`Shoonya-1.3B-v2.6` (Relevance + Index-Grounded `v6.3`)** — `23-KG` (`85` labels, `653` tok) | `BiomedQA-40` | **`18/40` (`45.0%`, `2.00x`)** | **`9/40` (`22.5%`)** | `0/40` | **`0/40` (`0.0%`)** | `3,480 ms` |

**Three empirical takeaways (`Samyama.ai/samyama-graph-enterprise#792`, `Samyama.ai/shoonya#122`):**
1. **Zero syntax & write-safety leakage (`0 / 264` on `1.3B`):** Closed-vocab `Schema-Lexer v6.3` + Pest AST verification eliminates malformed Cypher syntax (such as GPT-4o's `[:INTERACTS_WITH_GENE {interaction_type}]` failure on `dc_004` and invalid `(:Indication)-[:INTERACTS_WITH_GENE]->(:Gene)` topology on `xkg_006`) and natively emits ISO/IEC 39075 GPML (`MATCH ACYCLIC` on `sc_nlq_011`).
2. **Unpruned 23-KG schemas overflow SLM RoPE/KV budgets (`12,396 > 8,192` tokens); Steiner-6 pruning recovers `0.0% -> 22.5%`:** Without schema subgraph pruning, 75+-label federated schemas trigger `100%` fail-closed `HTTP 422` abstentions; `O(1)` B-tree index-grounded Steiner-6 subgraph pruning (`NLQ_MAX_SCHEMA_LABELS=6`) compresses prompts by `~15x` to `~790` tokens regardless of total KG count.
3. **Homonymous federated relations & `Schema-Lexer v6.3` index-grounded disambiguation (`samyama-graph-enterprise#794`, `shoonya-nlq-server#5`, `results/shoonya_sge_v63_2026_12_06/`):** Adding relevance-ordered catalogs, canonical B-tree literal binding, stratified per-triple `(Src, REL, Dst)` edge cardinalities, and human-readable display-property projection lifts `3-KG` `350M` strict oracle accuracy `3.75x` (`10.0% -> 37.5%`, `52.5%` verified execution) and doubles `23-KG` `1.3B` verified execution (`22.5% -> 45.0%`, `0/40` query errors), while `--strict-abstain` routes compositional `3+`-hop queries cleanly to Samyama's `97.5%` MCP tool tier.

## Command-Line MCP 216-Query Federation Runner (`.mcp.json`)

To execute and verify all `216` queries across all `15` CSV suites over standard stdio JSON-RPC 2.0 Model Context Protocol against the full `328,155,252`-node / `1,441,890,594`-edge federated store with strict read-only node preservation (`biomedqa#8`):

```bash
python mcp_cli_showcase_216q.py \
  --engine-url http://127.0.0.1:8080 \
  --queries ../samyama-graph-competitor-benchmarks/benchmarks/large-scale/queries \
  --queries ../samyama-graph-competitor-benchmarks/benchmarks/large-scale/federation-queries.csv \
  --oracle ../samyama-graph-competitor-benchmarks/benchmarks/large-scale/expected_rows.yaml \
  --expected-nodes 328154929 \
  --transcript-jsonl results/mcp_216q_328m_2026_12_06/mcp_216q_full_transcript.jsonl \
  --summary-json results/mcp_216q_328m_2026_12_06/mcp_216q_summary.json
```

Live execution logs (`215/216` strict oracle passes + `1` `OM07` `RowBudgetExceeded` safety guard in `382.36 s`, `pre_nodes == post_nodes == 328,155,252`, `all_nodes_preserved = true`) are stored in `results/mcp_216q_328m_2026_12_06/`.

## Hardware

All results verified on AWS g4dn.4xlarge (16 vCPU AMD EPYC, 62GB RAM, NVIDIA A10G) with all 3 KGs loaded (7.9M nodes, 28M edges). Results reproduced across 4 independent fresh-load runs.

## License

Apache License 2.0
