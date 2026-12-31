#!/usr/bin/env python3
"""Draw docs/screenshots/widgets.png from the examples in server/WIDGETS.md.

Every widget example on that page goes onto one page of a layout, which the integration checks and
the simulator draws. Needs Docker and the simulator image, see tools/simulate.py.
"""
import os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
IMAGE = os.environ.get("HA_IMAGE", "ghcr.io/home-assistant/home-assistant:stable")  # has the icons
BARS = {
    "bar1_l": {"icon": "mdi_lightbulb_on_48", "icon_color": "#FFC800", "sub": "sub", "label": "label"},
    "bar1_r": {"icon": "mdi_lock_48", "icon_color": "#4CAF50", "sub": "Door", "label": "Locked", "bg": "#12324F"},
    "bar2_l": {"sub": "no icon", "label": "label"},
    "bar2_r": None,
}

examples = [yaml.safe_load(block) for block in re.findall(r"```yaml\n(.*?)```", (REPO / "server" / "WIDGETS.md").read_text(), re.S)]
widgets = [w for e in examples if isinstance(e, list) for w in e if "type" in w]
buttons = next(e["buttons"] for e in examples if isinstance(e, dict) and "buttons" in e)
layout = {"pages": [{"id": "widgets", "name": "Widgets", "main": {"widgets": widgets}, "bars": BARS, "buttons": buttons},
                    {"id": "leaving", "name": "Leaving", "main": {"widgets": []}}]}
with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "layout.yaml").write_text(yaml.safe_dump(layout, allow_unicode=True))
    subprocess.run(["docker", "run", "--rm", "-i", "--network", "none", "-u", f"{os.getuid()}:{os.getgid()}", "-e", "PYTHONDONTWRITEBYTECODE=1",
                    "-v", f"{REPO}/server/buttonplus_panel:/integration:ro", "-v", f"{tmp}:/work", "--entrypoint", "python3", IMAGE,
                    "-", "/work/layout.yaml", "/work/export", "/integration"],
                   stdin=(REPO / "tools" / "export_layout.py").open(), check=True)
    subprocess.run([sys.executable, REPO / "tools" / "simulate.py", "--page=widgets", f"{tmp}/export", f"{tmp}/png"], check=True)
    shutil.copy(f"{tmp}/png/sim-widgets.png", REPO / "docs" / "screenshots" / "widgets.png")
