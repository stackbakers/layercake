#!/bin/sh
# Development adapter; runtime implementation is canonical under template/.
adapter_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec sh "$adapter_dir/../../template/infra/security/install-host.sh" "$@"
