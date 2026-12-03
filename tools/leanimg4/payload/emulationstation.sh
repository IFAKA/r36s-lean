#!/bin/bash
# Compat name only: EmulationStation is gone. The menu is installed under the old name; this keeps old callers working.
exec /usr/bin/emulationstation/emulationstation "$@"
