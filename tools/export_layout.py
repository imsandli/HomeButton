#!/usr/bin/env python3
"""Turn a layout file with fixed values into an export for tools/simulate.py, without a panel.

Needs Home Assistant's Python, because the icons come from its frontend package:

    docker exec -i homeassistant python - /config/demo-layout.yaml /config/demo-export < tools/export_layout.py

Templates are not rendered (there is no Home Assistant state here); they stay as text. For a
layout with templates use the service buttonplus_panel.export instead.
"""
import json, sys
from pathlib import Path

import yaml

INTEGRATION = Path(sys.argv[3] if len(sys.argv) > 3 else "/config/custom_components/buttonplus_panel")
sys.path.insert(0, str(INTEGRATION))
import icons  # noqa: E402
from layout import Layout  # noqa: E402

layout = Layout(yaml.safe_load(Path(sys.argv[1]).read_text()))
folder = Path(sys.argv[2])
(folder / "icons").mkdir(parents=True, exist_ok=True)
message = layout.config_message(lambda text: text)
(folder / "config.json").write_text(json.dumps(message, ensure_ascii=False))
(folder / "split.json").write_text(json.dumps(layout.split_messages(lambda text: text), ensure_ascii=False))
mdi_dir = icons.find_mdi_dir()
for asset_id in icons.ids_in(message):
    try:
        (folder / "icons" / f"{asset_id}.obic").write_bytes(icons.build(mdi_dir, asset_id))
    except (icons.IconError, OSError, ValueError) as err:
        print("missing icon", asset_id, err)
print("exported", [p["id"] for p in layout.raw["pages"]], "to", folder)
