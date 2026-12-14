#!/usr/bin/env bash
# Builds the deployment zips into dist/ (ADR-0005):
#   dist/runtime.zip  AgentCore Runtime direct code deploy: Linux arm64 wheels + our package at the root
#   dist/bridge.zip   Slack bridge Lambda: our package only (stdlib + boto3 come with the runtime)
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf dist && mkdir -p dist/runtime

uv export --frozen --no-dev --no-hashes --no-emit-project -o dist/requirements.txt >/dev/null
uv pip install --quiet --target dist/runtime --python-platform aarch64-manylinux2014 \
  --python-version 3.14 --only-binary=:all: -r dist/requirements.txt
cp -r src/agentic_sre dist/runtime/

find dist/runtime -name __pycache__ -type d -prune -exec rm -rf {} +
chmod -R u=rwX,go=rX dist/runtime  # Runtime needs 644 files / 755 dirs
(cd dist/runtime && zip -qrX ../runtime.zip .)
(cd src && zip -qrX ../dist/bridge.zip agentic_sre -x '*__pycache__*')
ls -lh dist/*.zip
