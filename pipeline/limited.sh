#!/bin/bash
# Run any command under the pipeline's shared memory cap (see limits.py): pipeline/limited.sh <command ...>
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
exec systemd-run --user --scope --quiet --collect --slice=mander.slice -p MemoryMax=8G -p MemorySwapMax=0 -p OOMPolicy=kill -- "$@"
