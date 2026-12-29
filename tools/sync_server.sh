#!/bin/sh
# Copy the Home Assistant integration from a running installation into this repo (server/).
#   tools/sync_server.sh /path/to/homeassistant/config
set -e
src="${1:?usage: tools/sync_server.sh <Home Assistant config folder>}/custom_components/buttonplus_panel"
dst="$(dirname "$0")/../server/buttonplus_panel"
mkdir -p "$dst"
rsync -a --delete --exclude __pycache__ "$src"/ "$dst"/
echo "copied $src -> $dst"
