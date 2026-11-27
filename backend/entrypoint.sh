#!/bin/sh
set -e

cd /backend

if [ ! -f "./src/net-merge/go.mod" ]; then
  echo "Error: backend/src/net-merge submodule is missing. Ensure submodules are checked out recursively." >&2
  exit 1
fi

make all
