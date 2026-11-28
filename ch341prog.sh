#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Atalho: ch341prog [opções]   |   ch341prog gui
D=$(dirname "$(readlink -f "$0")")
if [ "$1" = gui ]; then shift; exec env PYTHONPATH="$D" python3 -m ch341prog.gui "$@"; fi
exec env PYTHONPATH="$D" python3 -m ch341prog "$@"
