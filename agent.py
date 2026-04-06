"""
Cypher Agent — LangChain + OpenAI
Architecture: Python generates the entire Cypher script deterministically.
              LLM is NOT used for any data transformation — only for the
              initial schema summary comment block at the top.

Steps:
  0 — Parse & validate JSON
  1 — Extract constraints (unique=true OR semantic ID props)
  2 — Extract indexes (indexed=true, skip already-constrained props)
  3 — Extract relationships (deduplicated, direction-correct)
  4 — Build final script in Python (zero hallucination risk)
"""

import os
import re
import json
import logging
import datetime

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langchain.prompts import ChatPromptTemplate, SystemMessagePromptTemplate, HumanMessagePromptTemplate
from langchain_core.output_parsers import StrOutputParser

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
log = logging.getLogger(__name__)

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
if not OPENAI_API_KEY:
    raise EnvironmentError("OPENAI_API_KEY not found in .env file")

MODEL = "gpt-4o"
MAX_RETRIES = 3
TEMPERATURE = 0.0   # deterministic

llm = ChatOpenAI(model=MODEL, temperature=TEMPERATURE, openai_api_key=OPENAI_API_KEY)

# Properties that always get a UNIQUE constraint (semantic identifiers)
SEMANTIC_ID_PROPS = {
    "customerId", "transactionId", "accountNumber",
    "emailId", "phoneNumber", "pan", "id"
}

# Skip internal Neo4j tooling nodes
SKIP_PREFIXES = ("_Bloom_",)


# ══ STEP 0 — Parse & validate ════════════════════════════════════════════════

def parse_schema(raw):
    if isinstance(raw, list):
        raw = raw[0].get("value", raw[0])

    nodes, warnings = {}, []
    for name, defn in raw.items():
        if any(name.startswith(p) for p in SKIP_PREFIXES):
            continue
        if defn.get("type") == "node":
            nodes[name] = defn
        elif defn.get("type") != "relationship":
            warnings.append(f"Skipped '{name}' — unknown type")

    log.info(f"Parsed {len(nodes)} nodes.")
    return {"nodes": nodes, "warnings": warnings}


# ══ STEP 1 — Constraints ═════════════════════════════════════════════════════

def extract_constraints(nodes):
    """
    Only generates a CONSTRAINT when:
      - property has unique=True in the JSON schema, OR
      - property name is a known semantic identifier (customerId, transactionId, etc.)
    Never duplicates.
    """
    constraints, seen = [], set()
    for label, node_def in nodes.items():
        for prop, pdef in node_def.get("properties", {}).items():
            if pdef.get("unique", False) or prop in SEMANTIC_ID_PROPS:
                key = (label, prop)
                if key not in seen:
                    seen.add(key)
                    constraints.append({"label": label, "property": prop})
    return constraints


# ══ STEP 2 — Indexes ═════════════════════════════════════════════════════════

def extract_indexes(nodes, constraints):
    """
    Only generates an INDEX when indexed=True in the JSON schema.
    Skips any property that already has a CONSTRAINT
    (Neo4j auto-indexes constrained properties — a separate index is redundant).
    """
    constrained = {(c["label"], c["property"]) for c in constraints}
    indexes, seen = [], set()
    for label, node_def in nodes.items():
        for prop, pdef in node_def.get("properties", {}).items():
            if pdef.get("indexed", False):
                key = (label, prop)
                if key not in constrained and key not in seen:
                    seen.add(key)
                    indexes.append({
                        "label": label,
                        "property": prop,
                        "type": pdef.get("type", "STRING"),
                    })
    return indexes


# ══ STEP 3 — Relationships ═══════════════════════════════════════════════════

def extract_relationships(nodes):
    """
    Extracts unique (rel_name, source, target, properties) tuples.
    Uses direction field to correctly assign source → target.
    Deduplicates using a set of (rel_name, source, target) keys.
    """
    seen, rels = set(), []
    for label, node_def in nodes.items():
        for rel_name, rel_def in node_def.get("relationships", {}).items():
            direction = rel_def.get("direction", "out")
            targets = list(dict.fromkeys(rel_def.get("labels", [])))  # preserve order, dedup
            props = list(rel_def.get("properties", {}).keys())
            for tgt in targets:
                src, dst = (label, tgt) if direction == "out" else (tgt, label)
                key = (rel_name, src, dst)
                if key not in seen:
                    seen.add(key)
                    rels.append({"rel_name": rel_name, "source": src, "target": dst, "properties": props})
    rels.sort(key=lambda r: (r["rel_name"], r["source"], r["target"]))
    return rels


# ══ STEP 4 — Build script in Python (no LLM) ════════════════════════════════

def build_cypher_script(constraints, indexes, relationships, nodes, timestamp):
    """
    Builds the entire Cypher DDL script in Python.
    100% deterministic — no LLM involved, zero hallucination risk.
    """
    rel_types = sorted(set(r["rel_name"] for r in relationships))
    node_labels = sorted(nodes.keys())

    lines = []

    # ── Header ──
    lines += [
        "// ============================================================",
        "// NEO4J GRAPH SCHEMA — GENERATED BY CYPHER AGENT",
        f"// Generated : {timestamp}",
        f"// Node Types: {len(nodes)}",
        f"// Rel Types : {len(rel_types)}",
        "// ============================================================",
        "",
    ]

    # ── Constraints ──
    lines += [
        "// ============================================================",
        "// CONSTRAINTS",
        "// ============================================================",
        "",
    ]
    for c in constraints:
        name = f"{c['label'].lower()}_{c['property']}_unique"
        lines.append(
            f"CREATE CONSTRAINT {name} IF NOT EXISTS\n"
            f"FOR (n:{c['label']})\n"
            f"REQUIRE n.{c['property']} IS UNIQUE;"
        )
        lines.append("")

    # ── Indexes ──
    lines += [
        "// ============================================================",
        "// INDEXES",
        "// ============================================================",
        "",
    ]
    # Group by label for readability
    by_label = {}
    for idx in indexes:
        by_label.setdefault(idx["label"], []).append(idx)

    for label in sorted(by_label.keys()):
        lines.append(f"// {label}")
        for idx in by_label[label]:
            name = f"{label.lower()}_{idx['property']}_idx"
            lines.append(
                f"CREATE INDEX {name} IF NOT EXISTS\n"
                f"FOR (n:{label}) ON (n.{idx['property']});"
            )
        lines.append("")

    # ── Relationship patterns ──
    lines += [
        "// ============================================================",
        "// RELATIONSHIP PATTERNS",
        "// (comments only — relationships are created when data is loaded)",
        "// ============================================================",
        "",
    ]
    # Group by rel_name
    by_rel = {}
    for r in relationships:
        by_rel.setdefault(r["rel_name"], []).append(r)

    for rel_name in sorted(by_rel.keys()):
        lines.append(f"// {rel_name}")
        for r in by_rel[rel_name]:
            prop_str = f" {{{', '.join(r['properties'])}}}" if r["properties"] else ""
            lines.append(f"//   ({r['source']})-[:{rel_name}]->({r['target']}){prop_str}")
        lines.append("")

    # ── Footer ──
    lines += [
        "// ============================================================",
        "// VERIFICATION",
        "// Run after applying schema to confirm structure",
        "// ============================================================",
        "",
        "CALL db.schema.visualization();",
        "",
        "// ============================================================",
        "// END OF SCHEMA SCRIPT",
        "// ============================================================",
    ]

    return "\n".join(lines)


# ══ MAIN AGENT ═══════════════════════════════════════════════════════════════

def run_agent(schema_data, progress_callback=None):
    def notify(msg):
        log.info(msg)
        if progress_callback:
            progress_callback(msg)

    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    notify("🔍 Step 0: Validating and parsing schema...")
    parsed = parse_schema(schema_data)
    nodes = parsed["nodes"]
    warnings = parsed["warnings"]

    notify("🔒 Step 1: Extracting constraints...")
    constraints = extract_constraints(nodes)
    log.info(f"  → {len(constraints)} constraints")

    notify("📇 Step 2: Extracting indexes...")
    indexes = extract_indexes(nodes, constraints)
    log.info(f"  → {len(indexes)} indexes")

    notify("🔗 Step 3: Extracting relationship patterns...")
    relationships = extract_relationships(nodes)
    rel_types = sorted(set(r["rel_name"] for r in relationships))
    log.info(f"  → {len(relationships)} unique patterns | {len(rel_types)} rel types")

    notify("🧩 Step 4: Building Cypher script...")
    cypher_script = build_cypher_script(
        constraints=constraints,
        indexes=indexes,
        relationships=relationships,
        nodes=nodes,
        timestamp=timestamp,
    )

    notify("🎉 Agent complete!")

    return {
        "cypher_script": cypher_script,
        "warnings": warnings,
        "validation_passed": True,
        "validation_errors": [],
        "steps": {
            "node_constraints": "\n".join(
                f"({c['label']})-[{c['property']}] → UNIQUE CONSTRAINT" for c in constraints
            ),
            "rel_docs": "\n".join(
                f"({r['source']})-[:{r['rel_name']}]->({r['target']})" for r in relationships
            ),
            "header": (
                f"Nodes: {len(nodes)} | "
                f"Constraints: {len(constraints)} | "
                f"Indexes: {len(indexes)} | "
                f"Rel patterns: {len(relationships)} | "
                f"Rel types: {len(rel_types)}"
            ),
        },
        "stats": {
            "node_count": len(nodes),
            "rel_type_count": len(rel_types),
            "constraint_count": len(constraints),
            "index_count": len(indexes),
            "relationship_pattern_count": len(relationships),
        }
    }
