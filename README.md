# BiomedQA Benchmark

40 pharmacology questions over three independently built biomedical knowledge graphs, merged into a single store, designed to evaluate AI agent approaches for domain-specific data access.

> Part of the **Samyama** ecosystem — exercises three biomedical KGs via the graph engine at [samyama-ai/samyama-graph](https://github.com/samyama-ai/samyama-graph).
> Benchmark framework + ground-truth set; the underlying KG data lives in [pubmed-kg](https://github.com/samyama-ai/pubmed-kg), [clinicaltrials-kg](https://github.com/samyama-ai/clinicaltrials-kg), and [druginteractions-kg](https://github.com/samyama-ai/druginteractions-kg).

## Key Results

| Approach | Accuracy | Avg Latency | How |
|----------|----------|-------------|-----|
| **MCP tools** | **39/40 (98%)** | **920ms** | Pre-authored Cypher templates, deterministic |
| Text-to-Cypher (NLQ) | 34/40 (85%) | 1,846ms | Schema-aware NLQ endpoint (GPT-4o) |
| GPT-4o standalone | 30/40 (75%) | 2,805ms | Answers from training data, no database |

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

# 4. Run MCP tools benchmark (Cypher templates)
python runner.py --url http://localhost:8080

# 5. Run baselines (requires OpenAI API key + NLQ-configured tenant)
# See PLAYBOOK.md for tenant setup with schema-aware NLQ config
OPENAI_API_KEY=sk-... python baseline_runner.py --url http://localhost:8080 --tenant biomedqa
```

## Evaluation Approaches

### MCP Tools (98% accuracy)
Pre-authored Cypher templates with parameter substitution. The LLM selects which tool to call and provides arguments. The database executes the template deterministically. Zero schema errors.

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

### Why not test with other LLMs?

GPT-4o is the strongest available baseline. If GPT-4o can't beat MCP tools, weaker models won't either. The conclusion holds across model families.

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

## Hardware

All results verified on AWS g4dn.4xlarge (16 vCPU AMD EPYC, 62GB RAM, NVIDIA A10G) with all 3 KGs loaded (7.9M nodes, 28M edges). Results reproduced across 4 independent fresh-load runs.

## License

Apache License 2.0
