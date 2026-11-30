#!/usr/bin/env bash
# A five-minute demo of the app (docs/demo.md). Needs Docker with compose; nothing else.
#
# Usage: scripts/demo.sh [output dir, default demo_out]
# Starts the API and the dashboard on 127.0.0.1, analyses two designs, shows two refused
# requests, saves the reports, and leaves the stack running (stop it: docker compose down).
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=${1:-demo_out}
[[ "$OUT" =~ ^[A-Za-z0-9_./-]+$ ]] || { echo "bad output dir"; exit 2; }
API=http://127.0.0.1:8000
mkdir -p "$OUT"

docker image inspect siliconai:local >/dev/null 2>&1 || docker compose build
docker compose up -d --no-build
printf 'waiting for the API and the dashboard'
for _ in $(seq 1 60); do
  api=$(docker inspect -f '{{.State.Health.Status}}' siliconai-api-1 2>/dev/null || true)
  dash=$(docker inspect -f '{{.State.Health.Status}}' siliconai-dashboard-1 2>/dev/null || true)
  [ "$api" = healthy ] && [ "$dash" = healthy ] && break
  printf '.'; sleep 3
done
echo " api=$api dashboard=$dash"

analyse() {  # file platform out
  curl -fsS -F "files=@$1" --form-string "platform=$2" "$API/analyses" > "$3"
}

echo
echo "1) An 8-bit ALU on nangate45 (inside the training range):"
analyse tests/data/rtl/alu_case.sv nangate45 "$OUT/alu.json"
python3 scripts/check_analysis.py "$OUT/alu.json"
ID=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$OUT/alu.json")
curl -fsS "$API/analyses/$ID/report" > "$OUT/alu_report.html"

echo
echo "2) A 28-cell counter on sky130hd (smaller than any sky130hd training design):"
analyse tests/data/rtl/counter.sv sky130hd "$OUT/counter.json"
python3 scripts/check_analysis.py "$OUT/counter.json" --summary-only

echo
echo "3) RTL that tries to read a host file is refused before any tool runs:"
printf 'module m(output reg [7:0] x);\n  initial $readmemh("/etc/passwd", x);\nendmodule\n' > "$OUT/evil.v"
curl -sS -F "files=@$OUT/evil.v" --form-string platform=nangate45 "$API/analyses"; echo

echo
echo "4) An upload sent by another website's page is refused:"
curl -sS -H "Origin: http://evil.example" -F "files=@tests/data/rtl/counter.sv" \
  --form-string platform=nangate45 "$API/analyses"; echo

echo
echo "Reports: $OUT/alu.json, $OUT/alu_report.html, $OUT/counter.json"
echo "Dashboard: http://127.0.0.1:8501 (the History tab lists both analyses)"
echo "API docs:  $API/docs"
echo "Stop:      docker compose down   (add -v to delete the history volume)"
