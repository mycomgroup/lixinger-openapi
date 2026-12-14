#!/bin/bash
# Risk Monitor Rules Schema & AST Lint Validation Script
# Usage: ./scripts/validate-rules.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_ROOT="$(dirname "$SCRIPT_DIR")"

echo "=== Gate 1: Risk Monitor Rules Schema Validation ==="
python3 "$PLUGIN_ROOT/skills/risk-signal-engine/scripts/validate_rules.py"

echo ""
echo "=== Gate 2: Risk Monitor AST & Feature Registry Lint ==="
python3 "$PLUGIN_ROOT/skills/risk-signal-engine/scripts/lint_rules.py"
