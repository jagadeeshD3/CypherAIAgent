# Neo4j Cypher Agent
### LangChain · GPT-4o · Agentic Schema Conversion

Converts any Neo4j JSON schema file into a production-ready Cypher DDL script — with a browser UI, validation, and retry logic.

---

## 📁 File Structure

```
neo4j-cypher-agent/
│
├── agent.py              ← 🧠 The LangChain agent (all AI logic lives here)
├── server.py             ← 🌐 Flask web server (API backend)
├── run_agent_cli.py      ← 💻 CLI runner (use without the browser)
├── requirements.txt      ← 📦 Python dependencies
├── .env.example          ← 🔑 Template for your API key
│
└── frontend/
    └── index.html        ← 🖥️ Browser UI (drag-drop upload, script viewer, download)
```

---

## ▶️ How to Run (Step by Step)

### Step 1 — Clone / copy the project
Place all files in a folder, e.g. `neo4j-cypher-agent/`.

### Step 2 — Create your virtual environment
```bash
cd neo4j-cypher-agent
python -m venv venv
source venv/bin/activate        # Mac/Linux
venv\Scripts\activate           # Windows
```

### Step 3 — Install dependencies
```bash
pip install -r requirements.txt
```

### Step 4 — Set your API key
```bash
cp .env.example .env
# Open .env and replace sk-your-openai-api-key-here with your real key
```

### Step 5A — Run with the Browser UI (recommended)
```bash
python server.py
```
Open http://localhost:5000 in your browser.  
Drag & drop your `.json` schema → click **Generate** → view script → **Download**.

### Step 5B — Run from the terminal (headless / CI)
```bash
python run_agent_cli.py --input tesing.json --output neo4j_schema.cypher
```

---

## 🔄 How the Flow Works (Script by Script)

```
Your JSON file
      │
      ▼
[ server.py ]  ←── Browser sends POST /api/generate with JSON file
      │
      ▼
[ agent.py ] — run_agent()
      │
      ├── Step 0: validate_and_parse_schema()
      │     • Unwraps list/dict wrapper
      │     • Separates nodes vs relationships
      │     • Flags missing labels, warns about duplicate relationship names
      │
      ├── Step 1: NODE_PROMPT → LLM → node_constraints
      │     • Sends all node definitions to GPT-4o
      │     • LLM generates CREATE CONSTRAINT / CREATE INDEX for each node
      │     • Passes through run_with_retry() → local syntax validator → re-prompts if bad
      │
      ├── Step 2: REL_PROMPT → LLM → rel_docs
      │     • Sends full node schema (including relationships section)
      │     • LLM documents each relationship as a structured Cypher comment
      │     • Also generates indexes for any relationship properties
      │
      ├── Step 3: CONSTRAINT_PROMPT → LLM → header
      │     • Combines step 1 & 2 outputs
      │     • LLM adds metadata header (model name, timestamp, node/rel counts)
      │     • Adds CALL db.schema.visualization() as a verification hint
      │
      ├── Step 4: COMBINE_PROMPT → LLM → final_script
      │     • Merges all three sections into one ordered script
      │     • LLM deduplicates statements, ensures semicolons, adds END comment
      │     • run_with_retry() validates → if errors found, sends back for correction
      │
      └── Final validation_cypher_syntax() pass → reports any remaining warnings
              │
              ▼
      [ server.py ] returns JSON response to browser
              │
              ▼
      [ index.html ] renders syntax-highlighted script
              │
              └── Download button → GET /api/download → .cypher file saved to disk
```

---

## ❓ Question 4 — Retry Logic WITHOUT Neo4j

You asked: *"If Cypher invalid → regenerate. Do you need a Neo4j compiler?"*

**Short answer: No.** You do NOT need a running Neo4j database for the retry logic.

Here's exactly how it works:

### What the validator checks (regex-based, zero dependencies):
| Check | What it catches |
|-------|----------------|
| `MATCH` in DDL | LLM accidentally wrote data queries instead of schema |
| `MERGE` in DDL | LLM used wrong statement for constraints |
| Missing semicolons | Unterminated statements |
| Markdown backticks | LLM leaked ` ```cypher ``` ` fencing into the output |
| `IF NOT EXISTS` missing | Best-practice enforcement |

### Why this works without Neo4j:
The rules for valid Cypher DDL (schema creation) are simple and pattern-matchable. We're not running `MATCH (n) RETURN n` queries — we're generating `CREATE CONSTRAINT` and `CREATE INDEX` statements, whose syntax is very predictable.

### When would you want real Neo4j validation?
Only if you want to guarantee **runtime execution** (e.g., test against your actual graph version). For that, you'd add:
```python
from neo4j import GraphDatabase
driver = GraphDatabase.driver("bolt://localhost:7687", auth=("neo4j", "password"))
with driver.session() as session:
    session.run("EXPLAIN " + cypher_statement)  # dry run — no data written
```
But for a pure schema-generation agent, the local validator is sufficient and avoids the complexity of requiring a live database.

---

## 🧠 Why GPT-4o?

| Model | Reason |
|-------|--------|
| **gpt-4o** (chosen) | Best code generation, follows structured instructions reliably, handles large JSON payloads, lowest hallucination rate for syntax |
| gpt-3.5-turbo | Cheaper but inconsistent Cypher syntax on complex schemas |
| gpt-4-turbo | Similar quality but higher latency/cost than gpt-4o |

---

## ✅ Features Implemented

| Feature | Location |
|---------|----------|
| 🔍 Validation layer (missing labels, duplicate rels) | `agent.py → validate_and_parse_schema()` |
| 🔁 Retry logic with error feedback | `agent.py → run_with_retry()` |
| 🧩 Subtask splitting (4 steps) | `agent.py → run_agent()` |
| 📐 Structured output (JSON → Cypher plan) | All 4 prompts in `agent.py` |
| 🌐 Frontend upload popup | `frontend/index.html` |
| ⬇️ Script download | `server.py → /api/download` |
| 💻 CLI mode | `run_agent_cli.py` |
| 🔑 .env API key management | `agent.py → load_dotenv()` |
