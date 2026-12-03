#!/usr/bin/env bash
# Install or refresh kayak-gen's branch diff check in this clone.
set -eu
hooks_dir=$(git rev-parse --git-path hooks)
mkdir -p "$hooks_dir"
install -m 755 "$(dirname "$0")/pre-push" "$hooks_dir/pre-push"
echo "Installed kayak-gen's branch diff check at $hooks_dir/pre-push"
