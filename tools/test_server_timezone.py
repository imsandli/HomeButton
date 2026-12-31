#!/usr/bin/env python3
"""Tests of the time zone rules. The C library must see the same times with the rule as with the zone."""
from datetime import datetime
import os, sys, time, zoneinfo

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server", "buttonplus_panel"))
from timezone import posix_tz

assert posix_tz("Europe/Zurich") == "CET-1CEST,M3.5.0,M10.5.0/3"
assert posix_tz("America/New_York") == "EST5EDT,M3.2.0,M11.1.0"
assert posix_tz("UTC") == "UTC0"
assert posix_tz("Asia/Kathmandu") == "STD-5:45"
assert posix_tz("America/Nuuk") == "STD2DST,M3.5.0/0,M10.5.0/0"
for wrong in ("Nowhere/Town", "../../etc/passwd", ""):
    assert posix_tz(wrong) is None, wrong

none, checked = [], 0
start = 1798761600 + 12 * 3600  # 2027-01-01, noon: away from the hours in which clocks change
for name in sorted(zoneinfo.available_timezones()):
    rule = posix_tz(name)
    if rule is None:
        none.append(name)
        continue
    assert "<" not in rule and len(rule) <= 63, (name, rule)
    if name in ("Africa/Casablanca", "Africa/El_Aaiun", "Morocco"):
        continue  # the clock changes around Ramadan, which no rule can express
    os.environ["TZ"] = rule
    time.tzset()
    zone = zoneinfo.ZoneInfo(name)
    for day in range(0, 730, 5):
        at = start + day * 86400
        assert time.localtime(at)[:5] == datetime.fromtimestamp(at, zone).timetuple()[:5], (name, rule, at)
    checked += 1
print("ok", checked, "zones; without a rule:", none)
