#!/usr/bin/env python3
"""Write demo-layout.yaml: five example pages with fixed values, for the screenshots in docs/.

A real layout uses templates in place of the fixed texts (see ../example-layout.yaml).

    make_demo_layout.py          rain view on the weather page (demo-layout.yaml)
    make_demo_layout.py wind     the same layout after a press on the wind key (demo-layout-wind.yaml)

Colours: captions and resting icons take the colour of their page (gold, blue for weather, violet
for power); values are white; green = in order, orange = needs attention, red = problem.
"""
import json
from pathlib import Path

import sys

GREY, WHITE, YELLOW = "#A6A6A6", "#FFFFFF", "#FFC800"
RED, ORANGE, BLUE, LIME, GREEN = "#DB4437", "#F39C12", "#4A90D9", "#8BC34A", "#2E9E5B"
SKY, VIOLET = "#64B5F6", "#B39DDB"          # page colours of weather and power
OK, ATTENTION, PROBLEM = "#4CAF50", "#FF6D00", "#F44336"
SELECTED = "#12324F"                        # background of the key whose view is shown
VIEW = sys.argv[1] if len(sys.argv) > 1 else "rain"


def key(icon, sub, text, color=YELLOW, selected=False):
    """A key display: icon and small line in one colour, the state in white."""
    out = {"icon": icon, "icon_color": color, "sub_color": color, "sub": sub, "label": text}
    if selected:
        out["bg"] = SELECTED
    return out


def label(wid, text, align="top_left", x=6, y=4, size=14, color=GREY):
    return {"id": wid, "type": "label", "align": align, "x": x, "y": y, "size": size, "color": color, "text": text}


def graph(wid, bars, y, h, bar_w, gap, y_labels, x_labels):
    return {"id": wid, "type": "bar_graph", "align": "top_left", "x": 4, "y": y, "h": h, "bar_w": bar_w, "gap": gap,
            "min": 0, "max": 1, "size": 14, "color": GREY, "bars": bars, "y_labels": y_labels, "x_labels": x_labels}


def home():
    return {
        "id": "home", "name": "Home",
        "main": {"widgets": [
            label("in_t", "Inside", color=YELLOW), label("in", "21.4°", y=20, size=24, color=WHITE),
            {"id": "clock", "type": "clock", "fmt": "%H:%M", "align": "top_mid", "y": 2, "font": "montserrat", "size": 28},
            label("date", "Tue, 29 Dec", align="top_mid", x=0, y=36),
            label("out_t", "Outside", align="top_right", color=YELLOW), label("out", "7.0°", align="top_right", y=20, size=24, color=WHITE),
            {"id": "line", "type": "divider", "align": "top_mid", "y": 58, "w": 308},
            label("w_t", "Tomorrow: cloudy", y=62, color=YELLOW), label("w", "dry, 3–8°", y=78, size=18, color=WHITE),
            label("c1_t", "Today", y=106, color=YELLOW), label("c1", "Dentist 14:30", y=122, size=18, color=WHITE),
            label("c2_t", "Tomorrow", y=150, color=YELLOW), label("c2", "School holidays", y=166, size=18, color=WHITE),
            label("bin", "■ Paper collection tomorrow", align="bottom_left", y=18, color=ATTENTION),
        ]},
        "bars": {
            "bar1_l": key("mdi_lightbulb_on_48", "Lights", "3 on"),
            "bar1_r": key("mdi_garage_open_variant_48", "Garage", "Open", PROBLEM),
            "bar2_l": key("mdi_lock_48", "Door", "Locked", OK),
            "bar2_r": key("mdi_lock_clock_48", "Auto-lock", "Ready"),
            # a third bar, if the panel has one; entries for bars that are not there are ignored
            "bar3_l": key("mdi_music_48", "Music", "Off"),
            "bar3_r": key("mdi_shield_home_48", "Alarm", "Off", OK),
        },
    }


def weather():
    """Blue page. Each key chooses what the middle of the large display shows; the key whose view
    is up has a blue background. In a real layout one helper holds the view and the texts are
    templates that read it, so no firmware change is needed for such views."""
    if VIEW == "wind":
        title, right = "Wind in the next 12 hours", "up to 31 km/h"
        values = [0.35, 0.4, 0.45, 0.6, 0.8, 1.0, 0.9, 0.7, 0.55, 0.4, 0.35, 0.3]
        y_labels, hours = ["0", "31"], ["18:00 W", "21:00 W", "0:00 NW", "3:00 NW"]
    else:
        title, right = "Rain in the next 12 hours", "3.3 mm"
        values = [0, 0, 0.1, 0.4, 1.0, 0.7, 0.3, 0.1, 0, 0, 0.2, 0.5]
        y_labels, hours = ["0", "1 mm"], ["18:00 6°", "21:00 5°", "0:00 4°", "3:00 4°"]
    widgets = [
        label("o_t", "Outside", color=SKY), label("o", "7.0 °C", y=20, size=28, color=WHITE),
        {"id": "icon", "type": "icon", "align": "top_mid", "x": -34, "y": 2, "icon_color": YELLOW, "icon": "mdi_weather_partly_rainy_48"},
        label("h_t", "Humidity · Pressure", align="top_right", color=SKY), label("h", "77 % · 1025", align="top_right", y=24, size=18, color=WHITE),
        {"id": "line", "type": "divider", "align": "top_mid", "y": 58, "w": 308},
        label("r_t", title, y=58, color=SKY), label("r_s", right, align="top_right", y=58, color=WHITE),
        graph("rain", [{"v": v, "c": SKY} for v in values], y=76, h=34, bar_w=19, gap=4, y_labels=y_labels, x_labels=["", ""]),
    ]
    for i, text in enumerate(hours):
        widgets.append(label(f"t{i}", text, x=40 + 69 * i, y=128))
    widgets.append({"id": "line2", "type": "divider", "align": "top_mid", "y": 146, "w": 308})
    days = [("Wed", "cloudy", "3° / 8°"), ("Thu", "rainy", "3° / 7°"), ("Fri", "partly_cloudy", "2° / 6°"), ("Sat", "sunny", "1° / 5°")]
    for i, (day, icon, temp) in enumerate(days):
        x = -120 + 80 * i
        widgets += [
            label(f"d{i}n", day, align="top_mid", x=x, y=150, color=SKY),
            {"id": f"d{i}i", "type": "icon", "align": "top_mid", "x": x, "y": 167, "icon_color": WHITE, "icon": f"mdi_weather_{icon}_32"},
            label(f"d{i}t", temp, align="top_mid", x=x, y=202, color=WHITE),
        ]
    return {
        "id": "weather", "name": "Weather", "main": {"widgets": widgets},
        "bars": {
            "bar1_l": key("mdi_weather_windy_48", "Wind W", "12 km/h", SKY, selected=VIEW == "wind"),
            "bar1_r": key("mdi_weather_rainy_48", "Rain", "0.4 mm", SKY, selected=VIEW != "wind"),
            "bar2_l": key("mdi_white_balance_sunny_48", "UV", "2", SKY),
            "bar2_r": key("mdi_image_filter_hdr_48", "Summit", "-3°", SKY),
            "bar3_l": key("mdi_weather_sunset_down_48", "Sunset", "16:48", SKY),
            "bar3_r": key("mdi_water_percent_48", "Humidity", "77 %", SKY),
        },
    }


def power():
    cents = [30.8, 28.2, 27.3, 24.8, 26.5, 26.8, 23.9, 23.7, 23.6, 22.9, 19.5, 21.1,
             22.7, 23.4, 24.3, 22.4, 19.2, 16.5, 16.4, 16.4, 16.9, 19.9, 23.9, 29.6]
    top = max(cents)

    def colour(c):
        return RED if c >= 30 else ORANGE if c >= 27 else BLUE if c >= 23 else LIME if c >= 20 else GREEN

    return {
        "id": "power", "name": "Power",
        "main": {"widgets": [
            label("p_t", "Price now", color=VIOLET), label("p", "30.8 ct", y=20, size=28, color=RED),
            label("lvl", "very high", align="top_right", size=18, color=RED),
            label("avg", "24 h average: 22.9 ct", align="top_right", y=30),
            graph("bars", [{"v": round(c / top, 3), "c": colour(c)} for c in cents], y=62, h=118, bar_w=10, gap=2,
                  y_labels=["0", "31"], x_labels=["18:00", "to 18:00"]),
            label("best", "Cheapest at 12:00: 16.4 ct", align="bottom_left", y=14, color=LIME),
        ]},
        "bars": {
            "bar1_l": key("mdi_flash_48", "Now", "30.8 ct", VIOLET),
            "bar1_r": key("mdi_chart_bar_48", "Used 24 h", "14 kWh", VIOLET),
            "bar2_l": key("mdi_arrow_down_bold_circle_48", "12:00", "16.4 ct", VIOLET),
            "bar2_r": key("mdi_arrow_up_bold_circle_48", "18:00", "30.8 ct", VIOLET),
            "bar3_l": key("mdi_washing_machine_48", "Wash at", "12:00", VIOLET),
            "bar3_r": key("mdi_home_lightning_bolt_48", "House", "0.8 kW", VIOLET),
        },
    }


def heating():
    rows = [("Heat pump", "holding → 22.0°", WHITE), ("Water heater", "off · 57°", WHITE), ("Bathroom", "off → 18.0°", WHITE),
            ("Hallway", "heating → 15.0°", ATTENTION), ("Bedroom", "window open", ATTENTION)]
    widgets = [
        label("l_t", "Living room", color=YELLOW), label("l", "22.2° → 22.0°", y=20, size=28, color=WHITE),
        label("hum_t", "Humidity", align="top_right", color=YELLOW), label("hum", "44 %", align="top_right", y=24, size=18, color=WHITE),
        {"id": "line", "type": "divider", "align": "top_mid", "y": 54, "w": 308},
    ]
    for i, (name, value, color) in enumerate(rows):
        widgets += [label(f"r{i}n", name, y=60 + 33 * i, size=16, color=YELLOW),
                    label(f"r{i}v", value, align="top_right", y=60 + 33 * i, size=16, color=color)]
    return {
        "id": "heating", "name": "Heating", "main": {"widgets": widgets},
        "bars": {
            "bar1_l": key("mdi_sofa_48", "Living", "22.2°"),
            "bar1_r": key("mdi_heat_pump_48", "Pump", "idle"),
            "bar2_l": key("mdi_water_boiler_48", "Water", "57°"),
            "bar2_r": key("mdi_radiator_48", "Hallway", "13.4°", ATTENTION),
            "bar3_l": key("mdi_bed_48", "Bedroom", "18.1°"),
            "bar3_r": key("mdi_shower_48", "Bathroom", "17.6°"),
        },
    }


def solar():
    sun = [0, 0, 0, 0, 0, 0, 0, 0.05, 0.22, 0.48, 0.71, 0.9, 1.0, 0.94, 0.78, 0.52, 0.2, 0.03, 0, 0, 0, 0, 0, 0]
    use = [0.2, 0.18, 0.17, 0.17, 0.18, 0.25, 0.6, 0.85, 0.5, 0.35, 0.3, 0.45, 1.0, 0.55, 0.3, 0.3, 0.4, 0.7, 0.95, 0.8, 0.6, 0.45, 0.3, 0.22]
    return {
        "id": "solar", "name": "Solar",
        "main": {"widgets": [
            label("s_t", "Solar today", color=YELLOW), label("s", "18.4 kWh", y=20, size=28, color=WHITE),
            label("u_t", "Used · from the roof", align="top_right", color=YELLOW), label("u", "12.1 kWh · 71 %", align="top_right", y=24, size=18, color=WHITE),
            {"id": "line", "type": "divider", "align": "top_mid", "y": 58, "w": 308},
            label("g1", "Production", y=60, color=YELLOW), label("g1p", "peak 4.6 kW at 12:00", align="top_right", y=60),
            graph("sun", [{"v": v, "c": YELLOW} for v in sun], y=78, h=52, bar_w=10, gap=2, y_labels=["0", "4.6"], x_labels=["", ""]),
            label("g2", "Consumption", y=138, color=YELLOW), label("g2p", "peak 3.1 kW at 12:00", align="top_right", y=138),
            graph("use", [{"v": v, "c": GREEN if s >= v * 0.67 else BLUE} for v, s in zip(use, sun)], y=156, h=42, bar_w=10, gap=2,
                  y_labels=["0", "3.1"], x_labels=["0:00", "24:00"]),
        ]},
        "bars": {
            "bar1_l": key("mdi_solar_power_48", "Roof", "2.4 kW"),
            "bar1_r": key("mdi_home_lightning_bolt_48", "House", "0.8 kW"),
            "bar2_l": key("mdi_battery_70_48", "Battery", "76 %", OK),
            "bar2_r": key("mdi_transmission_tower_export_48", "To grid", "1.6 kW"),
            "bar3_l": key("mdi_car_electric_48", "Car", "62 %"),
            "bar3_r": key("mdi_water_boiler_48", "Water", "57°"),
        },
    }


layout = {
    "global": {
        # dims by its own clock from 22 to 6, 90 s after the last key press
        "brightness": {"main": 70, "bars": 60, "idle_timeout_s": 90, "main_dim": 25, "bars_dim": 22,
                       "led_idle_scale": 0.5, "dim_from_h": 22, "dim_to_h": 6},
        "main": {"bg": "#000000", "widgets": [
            {"id": "dots", "type": "page_dots", "align": "bottom_mid", "y": 3},
            {"id": "link", "type": "status_dot", "align": "bottom_right", "x": 4, "y": 3},  # green = server connected
        ]},
        "buttons": {"main_l": {"short": {"local": "page_prev"}}, "main_r": {"short": {"local": "page_next"}}},
    },
    "pages": [home(), weather(), power(), heating(), solar()],
}

if __name__ == "__main__":
    import yaml

    out = Path(__file__).with_name("demo-layout.yaml" if VIEW == "rain" else f"demo-layout-{VIEW}.yaml")
    head = "# Generated by make_demo_layout.py: five example pages with fixed values (screenshots in docs/).\n"
    out.write_text(head + yaml.safe_dump(layout, allow_unicode=True, sort_keys=False, default_flow_style=None, width=200))
    print(out, len(json.dumps(layout)), "bytes")
