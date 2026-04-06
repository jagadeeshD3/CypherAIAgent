"""
CLI entry point — run the agent directly from the terminal without the UI.

Usage:
  python run_agent_cli.py --input schema.json --output neo4j_schema.cypher
"""

import argparse
import json
import sys
import os
from pathlib import Path

from agent import run_agent


def main():
    parser = argparse.ArgumentParser(
        description="Neo4j Cypher Agent CLI — converts a JSON schema into Cypher DDL"
    )
    parser.add_argument(
        "--input", "-i",
        required=True,
        help="Path to the JSON schema file (e.g. tesing.json)"
    )
    parser.add_argument(
        "--output", "-o",
        default="neo4j_schema.cypher",
        help="Output file path (default: neo4j_schema.cypher)"
    )
    args = parser.parse_args()

    # Load
    input_path = Path(args.input)
    if not input_path.exists():
        print(f"❌ Input file not found: {input_path}")
        sys.exit(1)

    print(f"📂 Loading schema from: {input_path}")
    with open(input_path, "r", encoding="utf-8") as f:
        schema_data = json.load(f)

    print("🤖 Starting agent pipeline...\n")

    def print_progress(msg):
        print(f"  {msg}")

    try:
        result = run_agent(schema_data, progress_callback=print_progress)
    except Exception as e:
        print(f"\n❌ Agent failed: {e}")
        sys.exit(1)

    # Save output
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(result["cypher_script"])

    print(f"\n✅ Cypher script saved to: {output_path}")
    print(f"   Lines: {len(result['cypher_script'].splitlines())}")
    print(f"   Validation passed: {result['validation_passed']}")

    if result["warnings"]:
        print(f"\n⚠️  Schema warnings ({len(result['warnings'])}):")
        for w in result["warnings"]:
            print(f"   · {w}")

    if not result["validation_passed"]:
        print(f"\n⚠️  Validation issues ({len(result['validation_errors'])}):")
        for e in result["validation_errors"]:
            print(f"   · {e}")

    print("\n🎉 Done!")


if __name__ == "__main__":
    main()
