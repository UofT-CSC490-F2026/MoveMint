#!/usr/bin/env bash
# Regenerate diagram SVGs from their text sources. Needs Node.js (npx).
set -euo pipefail
cd "$(dirname "$0")"

# Full column-level schemas, drawn from the DBML specs.
npx -y @softwaretechnik/dbml-renderer@1.0.31 -i data-schema.dbml -o data-schema.svg
npx -y @softwaretechnik/dbml-renderer@1.0.31 -i gold_schema.dbml -o gold-schema.svg
npx -y @softwaretechnik/dbml-renderer@1.0.31 -i app_schema.dbml -o app-schema.svg
npx -y @softwaretechnik/dbml-renderer@1.0.31 -i exercise_gold_schema.dbml -o exercise-gold-schema.svg

# Mermaid diagrams. puppeteer is listed explicitly because npx doesn't always install it
# for mermaid-cli. mermaid-cli names outputs <name>-1.svg, <name>-2.svg, ... per diagram.
mmdc() { npx -y -p puppeteer@23.11.1 -p @mermaid-js/mermaid-cli@11.4.2 mmdc -b white "$@"; }
mmdc -i pipeline.md -o pipeline.svg
mv pipeline-1.svg pipeline.svg
mmdc -i schema-overview.md -o schema-overview.svg
mv schema-overview-1.svg silver-overview.svg
mv schema-overview-2.svg gold-overview.svg
