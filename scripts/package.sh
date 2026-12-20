#!/usr/bin/env bash
# Builds the deployment zips into dist/ (ADR-0005):
#   dist/runtime.zip  AgentCore Runtime direct code deploy: Linux arm64 wheels + our package at the root
#   dist/bridge.zip   Slack bridge Lambda: our package only (stdlib + boto3 come with the runtime)
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf dist && mkdir -p dist/runtime dist/bridge

uv export --frozen --no-dev --no-hashes --no-emit-project -o dist/requirements.txt >/dev/null
uv pip install --quiet --target dist/runtime --python-platform aarch64-manylinux2014 \
  --python-version 3.14 --only-binary=:all: -r dist/requirements.txt
cp -r src/agentic_sre dist/runtime/
cp -r src/agentic_sre dist/bridge/

# Reproducible zips: same inputs, same bytes. Terraform redeploys when a zip's hash changes,
# so file times and order must not depend on when or where the build ran.
for d in dist/runtime dist/bridge; do
  find "$d" -name __pycache__ -type d -prune -exec rm -rf {} +
  chmod -R u=rwX,go=rX "$d"  # Runtime needs 644 files / 755 dirs
  find "$d" -exec env TZ=UTC touch -h -t 198001010000 {} +
  (cd "$d" && find . -mindepth 1 | LC_ALL=C sort | zip -qX -@ "../$(basename "$d").zip")
done
ls -lh dist/*.zip
