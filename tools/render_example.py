#!/usr/bin/env python3
"""Test the example panel (server/example/) and draw the pictures in docs/screenshots/.

    tools/render_example.py [output dir]      # default: docs/screenshots

Starts a throwaway Home Assistant in Docker, without network, with the example and an invented
house (tools/example_house/), presses the panel's keys, checks what the automations did, and draws
the exported layouts with the simulator. A second one without any of the entities checks that no
template fails then. No real Home Assistant is touched, so the pictures hold
no private data. Needs Docker and the simulator image (see tools/simulate.py); takes about a minute.
"""
from concurrent.futures import ThreadPoolExecutor
import os, shutil, subprocess, sys, tempfile
from pathlib import Path

from PIL import Image

REPO = Path(__file__).resolve().parent.parent
IMAGE = os.environ.get("HA_IMAGE", "ghcr.io/home-assistant/home-assistant:stable")
PAGES = ("home", "weather", "bins", "power", "music", "leaving")
SHEETS = {
    "example-pages": [(p, p) for p in PAGES],
    "example-weather": [("weather", "weather"), ("weather-wind", "weather"), ("weather-uv", "weather"), ("weather-temperature", "weather")],
    "example-bins": [("bins", "bins"), ("bins-residual", "bins"), ("bins-weeks", "bins")],
    "example-power": [("power", "power"), ("power-usage", "power")],
    "example-music": [("music", "music")],
    "example-leaving": [("leaving", "leaving"), ("leaving-done", "leaving")],
}


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "docs" / "screenshots"
    out.mkdir(parents=True, exist_ok=True)
    example, house = REPO / "server" / "example", REPO / "tools" / "example_house"
    with tempfile.TemporaryDirectory() as tmp:
        config = Path(tmp) / "house"

        def home_assistant(empty):
            """Run the example in Home Assistant; with `empty` none of its entities exists."""
            folder = Path(tmp) / "empty" if empty else config
            for source, target in (
                (house / "configuration.yaml", "configuration.yaml"), (example / "package.yaml", "packages/panel.yaml"),
                (example / "panel.jinja", "custom_templates/panel.jinja"), (example / "layout.yaml", "buttonplus/panel.yaml"),
            ):
                (folder / target).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(source, folder / target)
            if empty:
                with (folder / "configuration.yaml").open("a") as file:
                    file.write("  empty: true\n")  # below demo_house:
            ignore = shutil.ignore_patterns("__pycache__")
            shutil.copytree(REPO / "server" / "buttonplus_panel", folder / "custom_components" / "buttonplus_panel", ignore=ignore)
            shutil.copytree(house / "demo_house", folder / "custom_components" / "demo_house", ignore=ignore)
            run = subprocess.run(
                ["docker", "run", "--rm", "--network", "none", "-u", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp", "-v", f"{folder}:/config",
                 "--entrypoint", "timeout", IMAGE, "90", "python3", "-m", "homeassistant", "-c", "/config"], capture_output=True, text=True)
            result = folder / "result.txt"
            text = result.read_text() if result.exists() else "Home Assistant did not get to the test"
            if text != "ok":
                raise RuntimeError(f"{run.stdout[-6000:]}\n{run.stderr[-3000:]}\n{text}")
            if os.environ.get("VERBOSE"):
                print(run.stdout[-6000:], run.stderr[-3000:])
            print("checks passed:", "without any entity" if empty else "invented house")

        with ThreadPoolExecutor(2) as pool:
            list(pool.map(home_assistant, (False, True)))

        def draw(part):
            export, page = part
            png = Path(tmp) / "png" / export
            sim = subprocess.run([sys.executable, str(REPO / "tools" / "simulate.py"), f"--page={page}", str(config / "exports" / export), str(png)],
                                 capture_output=True, text=True)
            if sim.returncode or not (png / f"sim-{page}.png").exists():
                raise RuntimeError(f"{export}: {sim.stdout}{sim.stderr}")
            return part, Image.open(png / f"sim-{page}.png").convert("RGB"), sim.stdout.splitlines()[0]

        shots = {}
        with ThreadPoolExecutor(4) as pool:
            for part, image, figures in pool.map(draw, dict.fromkeys(p for parts in SHEETS.values() for p in parts)):
                shots[part] = image
                print(part[0], figures)
        for name, parts in SHEETS.items():
            images, gap = [shots[part] for part in parts], 16
            columns = min(len(images), 3 if len(images) == 6 else 4)
            width, height = images[0].width + gap, images[0].height + gap
            sheet = Image.new("RGB", (columns * width - gap, -(-len(images) // columns) * height - gap), (90, 90, 90))
            for n, image in enumerate(images):
                sheet.paste(image, (n % columns * width, n // columns * height))
            sheet.save(out / f"{name}.png", optimize=True)
            print("written", out / f"{name}.png")


main()
