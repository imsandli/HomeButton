#!/usr/bin/env python3
"""Render an exported layout with the firmware's own UI code and write PNGs.

    tools/simulate.py [--one-piece] [--bars=N] [--page=ID] [export dir] [output dir]

--bars=N draws a panel with N bars (0 to 3, default 2), --page=ID only that page.

The memory figures are exact for this allocator: glibc's per-thread cache of freed blocks is
switched off, because it would count freed blocks as used.

By default the layout is fed the way the server sends it to our firmware: every page separately
(split.json), so only the visible page is in memory. --one-piece feeds the whole layout at once,
as the original HomeButton Studio does, for comparison.

The export comes from the HA service buttonplus_panel.export (layout with current values plus
icons). One PNG per page is written, and sim.png with all pages side by side. The simulator
(sim/) is built on first use; rebuild with sim/build.sh after firmware changes.
"""
import json, os, subprocess, sys, tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CONFIG = Path(os.environ.get("HA_CONFIG", "/config"))  # Home Assistant's config folder
sys.path.insert(0, str(REPO / "server" / "buttonplus_panel"))
from screenshot import Screenshot  # noqa: E402  (the server's own assembler)
from PIL import Image  # noqa: E402
import io, os  # noqa: E402

IMAGE = "buttonplus-sim:1"  # built from sim/Dockerfile: docker build -t buttonplus-sim:1 sim


def docker(args, entrypoint):
    user = f"{os.getuid()}:{os.getgid()}"
    return subprocess.run(["docker", "run", "--rm", "-u", user, "-e", "HOME=/tmp", *args, "--entrypoint", entrypoint, IMAGE],
                          capture_output=True, text=True)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    bars = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--bars=")), "2")
    one_piece = "--one-piece" in sys.argv or not ((Path(args[0]) if args else CONFIG / "buttonplus" / "export" / os.environ.get("PANEL", "hall")) / "split.json").exists()
    source = "config.json" if one_piece else "split.json"
    export = Path(args[0]) if len(args) > 0 else CONFIG / "buttonplus" / "export" / os.environ.get("PANEL", "hall")
    out = Path(args[1]) if len(args) > 1 else CONFIG / "buttonplus" / "shots"
    out.mkdir(parents=True, exist_ok=True)
    if not (REPO / "sim" / "build" / "sim").exists():
        r = docker(["-v", f"{REPO}:/project"], "/project/sim/build.sh")
        print(r.stdout[-300:], r.stderr[-300:])
    pages = [p["id"] for p in json.loads((export / "config.json").read_text())["payload"]["pages"]]
    only = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--page=")), None)
    if only is not None:
        if only not in pages:
            sys.exit(f"no page {only!r}, there are: {', '.join(pages)}")
        pages = [only]
    with tempfile.TemporaryDirectory() as tmp:
        script = " ; ".join(
            f"rm -rf /fs/* ; GLIBC_TUNABLES=glibc.malloc.tcache_count=0 {os.environ.get('SIM_ENV', '')} /project/sim/build/sim /in/{source} /in/icons /out/{p}.shot {p} {bars} > /out/{p}.json 2> /out/{p}.log"
            for p in pages
        )
        (Path(tmp) / "run.sh").write_text("#!/bin/sh\n" + script + "\n")
        os.chmod(Path(tmp) / "run.sh", 0o755)
        r = docker(["-v", f"{REPO}:/project:ro", "-v", f"{export}:/in:ro", "-v", f"{tmp}:/out", "--tmpfs", "/fs:exec,uid=%d" % os.getuid()], "/out/run.sh")
        if r.returncode:
            print("simulator failed:", r.stderr[-500:])
        images = []
        for page in pages:
            log = (Path(tmp) / f"{page}.log").read_text().strip()
            stats = (Path(tmp) / f"{page}.json").read_text().strip()
            print(page, stats)
            if log:
                print("  " + log.replace("\n", "\n  ")[:1500])
            shot = Screenshot()
            data = (Path(tmp) / f"{page}.shot").read_bytes()
            pos = 0
            while pos < len(data):
                end = data.index(b"\n", pos)
                head = json.loads(data[pos:end])
                shot.header(head)
                shot.pixels(data[end + 1:end + 1 + head["len"]])
                pos = end + 1 + head["len"]
            png = shot.png()
            if png is None:
                print("  no picture")
                continue
            (out / f"sim-{page}.png").write_bytes(png)
            images.append(Image.open(io.BytesIO(png)))
    if images:
        gap = 16
        sheet = Image.new("RGB", (sum(i.width for i in images) + gap * (len(images) - 1), max(i.height for i in images)), (90, 90, 90))
        x = 0
        for image in images:
            sheet.paste(image, (x, 0))
            x += image.width + gap
        sheet.save(out / "sim.png")
        print("written", out / "sim.png")


main()
