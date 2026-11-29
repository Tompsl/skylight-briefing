"""
Morning Briefing for Skylight
-----------------------------
Builds a calendar feed (briefing.ics) with one all-day event per day.
The title is a short summary you can read at a glance on the Skylight;
the description has the detail.

Runs once or twice a day on GitHub Actions. Every source is optional:
if one fails (no internet, missing key), that line is just left out.

Secrets (set in GitHub, never in this file):
  PSL_ICS_URL         - your published Outlook calendar link
  TOMTOM_KEY          - free TomTom key, for drive time to the office
  SHOPIFY_TOKEN       - Shopify Admin API token (read_orders), for JonTec sales
  FRANKIE_ICS_URL     - Frankie's published Outlook.com calendar link (to spot London days)
"""

import datetime as dt
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).parent
CONFIG = json.loads((HERE / "config.json").read_text())
TZ = ZoneInfo(CONFIG["timezone"])
SAMPLE = "--sample" in sys.argv  # offline test mode, uses sample_data.json


# ---------------------------------------------------------------- helpers

def fetch(url, headers=None, data=None, timeout=20):
    req = urllib.request.Request(url, headers=headers or {}, data=data)
    req.add_header("User-Agent", "skylight-briefing/1.0")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def fetch_json(url, **kw):
    return json.loads(fetch(url, **kw))


def safe(name, fn, default=None):
    """Run one source; never let it break the whole briefing."""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        print(f"[skip] {name}: {e}", file=sys.stderr)
        return default


def load_sample():
    return json.loads((HERE / "sample_data.json").read_text())


# ---------------------------------------------------------------- weather

WMO = {  # weather code -> (emoji, words)
    0: ("☀️", "Sunny"), 1: ("🌤️", "Mostly sunny"), 2: ("⛅", "Partly cloudy"),
    3: ("☁️", "Cloudy"), 45: ("🌫️", "Fog"), 48: ("🌫️", "Freezing fog"),
    51: ("🌦️", "Light drizzle"), 53: ("🌦️", "Drizzle"), 55: ("🌧️", "Heavy drizzle"),
    56: ("🌧️", "Freezing drizzle"), 57: ("🌧️", "Freezing drizzle"),
    61: ("🌦️", "Light rain"), 63: ("🌧️", "Rain"), 65: ("🌧️", "Heavy rain"),
    66: ("🌧️", "Freezing rain"), 67: ("🌧️", "Freezing rain"),
    71: ("🌨️", "Light snow"), 73: ("🌨️", "Snow"), 75: ("❄️", "Heavy snow"),
    77: ("🌨️", "Snow grains"), 80: ("🌦️", "Showers"), 81: ("🌧️", "Heavy showers"),
    82: ("⛈️", "Violent showers"), 85: ("🌨️", "Snow showers"), 86: ("❄️", "Heavy snow showers"),
    95: ("⛈️", "Thunderstorms"), 96: ("⛈️", "Thunder and hail"), 99: ("⛈️", "Thunder and hail"),
}


def get_weather():
    if SAMPLE:
        return load_sample()["weather"]
    h = CONFIG["home"]
    q = urllib.parse.urlencode({
        "latitude": h["lat"], "longitude": h["lon"], "timezone": CONFIG["timezone"],
        "forecast_days": CONFIG["days_ahead"],
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,"
                 "wind_gusts_10m_max,sunrise,sunset",
        "hourly": "precipitation_probability,precipitation",
        "wind_speed_unit": "mph",
    })
    return fetch_json(f"https://api.open-meteo.com/v1/forecast?{q}")


def weather_for(day, w):
    """Return a dict of weather facts for one date, or None."""
    d = w["daily"]
    key = day.isoformat()
    if key not in d["time"]:
        return None
    i = d["time"].index(key)
    code = d["weather_code"][i]
    emoji, words = WMO.get(code, ("🌡️", "Weather"))

    # first hour of the day (7am-9pm) with a real chance of rain
    rain_from = None
    hr = w.get("hourly", {})
    for t, p, mm in zip(hr.get("time", []), hr.get("precipitation_probability", []),
                        hr.get("precipitation", [])):
        if t.startswith(key):
            hour = int(t[11:13])
            if 7 <= hour <= 21 and (p or 0) >= 50 and (mm or 0) > 0.1:
                rain_from = hour
                break

    return {
        "emoji": emoji, "words": words,
        "hi": round(d["temperature_2m_max"][i]), "lo": round(d["temperature_2m_min"][i]),
        "rain_mm": d["precipitation_sum"][i] or 0,
        "gust": round(d["wind_gusts_10m_max"][i] or 0),
        "sunrise": d["sunrise"][i][11:16], "sunset": d["sunset"][i][11:16],
        "rain_from": rain_from,
    }


def hour_label(h):
    return "12pm" if h == 12 else (f"{h - 12}pm" if h > 12 else f"{h}am")


# ---------------------------------------------------------------- bank holidays

def get_bank_holidays():
    if SAMPLE:
        return load_sample()["bank_holidays"]
    data = fetch_json("https://www.gov.uk/bank-holidays.json")
    return {e["date"]: e["title"] for e in data["england-and-wales"]["events"]}


# ---------------------------------------------------------------- clocks

def last_sunday(year, month):
    d = dt.date(year, month + 1, 1) - dt.timedelta(days=1) if month < 12 else dt.date(year, 12, 31)
    return d - dt.timedelta(days=(d.weekday() + 1) % 7)


def clock_change_note(day):
    """Note on the Saturday before the clocks change."""
    fwd = last_sunday(day.year, 3) - dt.timedelta(days=1)
    back = last_sunday(day.year, 10) - dt.timedelta(days=1)
    if day == fwd:
        return "🕐 Clocks go forward tonight (lose an hour)"
    if day == back:
        return "🕐 Clocks go back tonight (extra hour in bed)"
    return None


# ---------------------------------------------------------------- bins

def bin_note(day):
    b = CONFIG["bins"]
    first = dt.date.fromisoformat(b["first_collection"])
    step = 7 * b["every_weeks"]
    diff = (day - first).days
    if diff >= 0 and diff % step == 0:
        return "today", "🗑️ Bin day"
    if diff + 1 >= 0 and (diff + 1) % step == 0:
        return "eve", "🗑️ Bins out tonight"
    return None, None


# ---------------------------------------------------------------- wedding

def wedding_notes(day):
    wd = dt.date.fromisoformat(CONFIG["wedding"]["date"])
    days = (wd - day).days
    notes = []
    if days > 1:
        notes.append(f"💍 {days} days to go")
    elif days == 1:
        notes.append("💍 Wedding tomorrow!")
    elif days == 0:
        notes.append("💍 Wedding day! Congratulations Tom & Frankie")
    for m in CONFIG.get("milestones", []):
        if m["days_before"] == days and days > 1:
            if "days to" in m["text"]:
                notes = []  # milestone already says the count
            notes.append(f"💍 {m['text']}")
    return days, notes


# ---------------------------------------------------------------- Spurs

def get_spurs():
    if SAMPLE:
        return load_sample()["spurs"]
    team = CONFIG["spurs"]["espn_team_id"]
    events = {}
    for league in ["eng.1", "uefa.champions", "uefa.europa", "uefa.europa.conf",
                   "eng.fa", "eng.league_cup"]:
        for extra in ["", "?fixture=true"]:
            url = (f"https://site.api.espn.com/apis/site/v2/sports/soccer/"
                   f"{league}/teams/{team}/schedule{extra}")
            data = safe(f"spurs {league}{extra}", lambda u=url: fetch_json(u), {})
            for e in (data or {}).get("events", []):
                events[e["id"]] = e
    out = []
    for e in events.values():
        comp = e["competitions"][0]
        sides = {c["homeAway"]: c for c in comp["competitors"]}
        spurs_home = sides["home"]["team"]["id"] == team
        us, them = (sides["home"], sides["away"]) if spurs_home else (sides["away"], sides["home"])

        def score(c):
            s = c.get("score")
            return s.get("displayValue") if isinstance(s, dict) else s

        out.append({
            "kickoff": e["date"],
            "opponent": them["team"]["displayName"],
            "home": spurs_home,
            "completed": comp["status"]["type"].get("completed", False),
            "us": score(us), "them": score(them),
        })
    return out


def spurs_notes(day, matches):
    name = CONFIG["spurs"]["short_name"]
    notes = []
    for m in matches:
        ko = dt.datetime.fromisoformat(m["kickoff"].replace("Z", "+00:00")).astimezone(TZ)
        vs = f"v {m['opponent']}" + (" (H)" if m["home"] else " (A)")
        if ko.date() == day and not m["completed"]:
            notes.append(f"⚽ {name} {vs}, {ko.strftime('%-I:%M%p').lower()}")
        if ko.date() == day - dt.timedelta(days=1) and m["completed"] and m["us"] is not None:
            us, them = int(float(m["us"])), int(float(m["them"]))
            word = "won" if us > them else ("lost" if us < them else "drew")
            notes.append(f"⚽ {name} {word} {us}–{them} {vs}")
    return notes


# ---------------------------------------------------------------- PSL day

def unfold(text):
    return re.sub(r"\r?\n[ \t]", "", text)


def get_psl_events():
    if SAMPLE:
        return load_sample()["psl_events"]
    url = os.environ.get("PSL_ICS_URL")
    if not url:
        return None
    ics = unfold(fetch(url))
    events = []
    for block in ics.split("BEGIN:VEVENT")[1:]:
        m = re.search(r"^DTSTART([^:\n]*):(\S+)", block, re.M)
        if not m:
            continue
        params, val = m.group(1), m.group(2)
        if "VALUE=DATE" in params and "T" not in val:
            continue  # skip all-day items, only count timed appointments
        if val.endswith("Z"):
            start = dt.datetime.strptime(val, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
        else:
            start = dt.datetime.strptime(val[:15], "%Y%m%dT%H%M%S").replace(tzinfo=TZ)
        if re.search(r"^STATUS:CANCELLED", block, re.M) or "Canceled:" in block:
            continue
        # Recurring meetings: only handle simple weekly repeats.
        rrule = re.search(r"^RRULE:(.*)$", block, re.M)
        events.append({"start": start.astimezone(TZ).isoformat(),
                       "rrule": rrule.group(1).strip() if rrule else None})
    return events


def psl_starts_on(day, events):
    starts = []
    for e in events:
        s = dt.datetime.fromisoformat(e["start"]).astimezone(TZ)
        rr = e.get("rrule") or ""
        if s.date() == day:
            starts.append(s.time())
        elif "FREQ=WEEKLY" in rr and s.date() < day:
            interval = int(re.search(r"INTERVAL=(\d+)", rr).group(1)) if "INTERVAL=" in rr else 1
            until = re.search(r"UNTIL=(\d{8})", rr)
            if until and day > dt.datetime.strptime(until.group(1), "%Y%m%d").date():
                continue
            byday = re.search(r"BYDAY=([A-Z,]+)", rr)
            days = byday.group(1).split(",") if byday else [["MO", "TU", "WE", "TH", "FR", "SA", "SU"][s.weekday()]]
            code = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"][day.weekday()]
            weeks = (day - s.date()).days // 7
            if code in days and weeks % interval == 0:
                starts.append(s.time())
    return sorted(starts)


def psl_note(day, events):
    starts = psl_starts_on(day, events)
    if not starts:
        return None
    first = starts[0].strftime("%-I:%M%p").lower().replace(":00", "")
    n = len(starts)
    return f"📋 PSL: {n} appointment{'s' if n != 1 else ''}, first at {first}"


# ---------------------------------------------------------------- journey

def get_drive_minutes(day):
    if SAMPLE:
        return load_sample()["drive_minutes"]
    key = os.environ.get("TOMTOM_KEY")
    if not key:
        return None
    h, o = CONFIG["home"], CONFIG["office"]
    hh, mm = map(int, CONFIG["leave_for_office_at"].split(":"))
    depart = dt.datetime.combine(day, dt.time(hh, mm), TZ)
    if depart < dt.datetime.now(TZ):
        depart = dt.datetime.now(TZ) + dt.timedelta(minutes=1)
    q = urllib.parse.urlencode({"key": key, "traffic": "true",
                                "departAt": depart.isoformat(timespec="seconds")})
    url = (f"https://api.tomtom.com/routing/1/calculateRoute/"
           f"{h['lat']},{h['lon']}:{o['lat']},{o['lon']}/json?{q}")
    secs = fetch_json(url)["routes"][0]["summary"]["travelTimeInSeconds"]
    return round(secs / 60)


# ---------------------------------------------------------------- Frankie

def get_frankie_events():
    """Frankie's calendar (published Outlook.com link): which days say London / off work."""
    if SAMPLE:
        return load_sample()["frankie_events"]
    url = os.environ.get("FRANKIE_ICS_URL")
    if not url:
        return []
    ics = unfold(fetch(url))
    out = []
    for block in ics.split("BEGIN:VEVENT")[1:]:
        summ = re.search(r"^SUMMARY[^:\n]*:(.*)$", block, re.M)
        start = re.search(r"^DTSTART[^:\n]*:(\d{8})", block, re.M)
        end = re.search(r"^DTEND[^:\n]*:(\d{8})(T?)", block, re.M)
        if not (summ and start):
            continue
        s = dt.datetime.strptime(start.group(1), "%Y%m%d").date()
        e = dt.datetime.strptime(end.group(1), "%Y%m%d").date() if end else s
        if end and end.group(2) == "T":
            e += dt.timedelta(days=1)  # timed event: include its end day
        if e <= s:
            e = s + dt.timedelta(days=1)
        out.append({"start": s.isoformat(), "end": e.isoformat(),
                    "summary": summ.group(1).replace("\\,", ",").strip()})
    return out


def frankie_day_type(day, events):
    """'off', 'london' or 'harlow' (default on weekdays); None at weekends."""
    f = CONFIG["frankie"]
    hits = [e["summary"] for e in events
            if dt.date.fromisoformat(e["start"]) <= day < dt.date.fromisoformat(e["end"])]
    if any(k.lower() in h.lower() for h in hits for k in f["off_keywords"]):
        return "off"
    if any(f["london_keyword"].lower() in h.lower() for h in hits):
        return "london"
    return "harlow" if day.weekday() < 5 else None


def drive_minutes_arriving(day, dest, arrive):
    key = os.environ.get("TOMTOM_KEY")
    if not key:
        return None
    h = CONFIG["home"]
    hh, mm = map(int, arrive.split(":"))
    at = dt.datetime.combine(day, dt.time(hh, mm), TZ)
    q = urllib.parse.urlencode({"key": key, "traffic": "true",
                                "arriveAt": at.isoformat(timespec="seconds")})
    url = (f"https://api.tomtom.com/routing/1/calculateRoute/"
           f"{h['lat']},{h['lon']}:{dest['lat']},{dest['lon']}/json?{q}")
    return round(fetch_json(url)["routes"][0]["summary"]["travelTimeInSeconds"] / 60)


def london_train(day):
    """Latest train from Broxbourne that gets Frankie to the office by arrive_by."""
    if SAMPLE:
        return load_sample()["frankie_train"]
    f = CONFIG["frankie"]
    o = f["london_office"]
    q = urllib.parse.urlencode({
        "date": day.strftime("%Y%m%d"), "time": f["arrive_by"].replace(":", ""),
        "timeIs": "Arriving",
        "mode": "national-rail,tube,elizabeth-line,overground,walking"})
    data = fetch_json(f"https://api.tfl.gov.uk/Journey/JourneyResults/"
                      f"{f['station']['tfl_id']}/to/{o['lat']},{o['lon']}?{q}")
    hh, mm = map(int, f["arrive_by"].split(":"))
    deadline = dt.datetime.combine(day, dt.time(hh, mm))
    best = None
    for j in data.get("journeys", []):
        if dt.datetime.fromisoformat(j["arrivalDateTime"]) > deadline:
            continue
        rail = next((l for l in j["legs"] if l["mode"]["id"] != "walking"), None)
        if not rail:
            continue
        dep = dt.datetime.fromisoformat(rail["departureTime"])
        if best is None or dep > best["dep"]:
            route = " → ".join(l["instruction"]["summary"] for l in j["legs"]
                               if l["mode"]["id"] != "walking")
            best = {"dep": dep, "arrive": dt.datetime.fromisoformat(j["arrivalDateTime"]),
                    "route": route}
    if not best:
        return None
    return {"train": best["dep"].strftime("%H:%M"), "arrive": best["arrive"].strftime("%H:%M"),
            "route": best["route"]}


def frankie_note(day, kind):
    f = CONFIG["frankie"]
    fmt = lambda t: t.strftime("%-I:%M%p").lower()  # noqa: E731
    if kind == "london":
        tr = london_train(day)
        if not tr:
            return None, None
        dep = dt.datetime.combine(day, dt.time.fromisoformat(tr["train"]))
        leave = dep - dt.timedelta(minutes=f["walk_to_station_mins"])
        title = f"🚆 F: leave {fmt(leave)}"
        line = (f"🚆 Frankie (London): leave home by {fmt(leave)}, walk to Broxbourne for the "
                f"{fmt(dep)} train. {tr['route']}. In the office by {fmt(dt.datetime.combine(day, dt.time.fromisoformat(tr['arrive'])))}")
        return title, line
    if kind == "harlow":
        mins = load_sample()["frankie_drive"] if SAMPLE else drive_minutes_arriving(
            day, f["harlow_office"], f["arrive_by"])
        if not mins:
            return None, None
        hh, mm = map(int, f["arrive_by"].split(":"))
        leave = dt.datetime.combine(day, dt.time(hh, mm)) - dt.timedelta(minutes=mins)
        return (f"🚗 F: leave {fmt(leave)}",
                f"🚗 Frankie (Harlow): about {mins} mins, leave by {fmt(leave)} to arrive for {f['arrive_by']}")
    return None, None


# ---------------------------------------------------------------- JonTec

def get_jontec_sales(day):
    """Orders placed yesterday (since midnight to midnight)."""
    if SAMPLE:
        return load_sample()["jontec"]
    token = os.environ.get("SHOPIFY_TOKEN")
    if not token:
        return None
    start = dt.datetime.combine(day - dt.timedelta(days=1), dt.time(0), TZ)
    end = start + dt.timedelta(days=1)
    q = (f"created_at:>='{start.isoformat()}' AND created_at:<'{end.isoformat()}' "
         f"AND -status:cancelled")
    gql = {"query": """query($q:String!){ orders(first:100, query:$q){
              edges{ node{ totalPriceSet{ shopMoney{ amount } } } } } }""",
           "variables": {"q": q}}
    shop = CONFIG["jontec"]["shop_domain"]
    data = fetch_json(f"https://{shop}/admin/api/2025-10/graphql.json",
                      headers={"X-Shopify-Access-Token": token,
                               "Content-Type": "application/json"},
                      data=json.dumps(gql).encode())
    edges = data["data"]["orders"]["edges"]
    total = sum(float(e["node"]["totalPriceSet"]["shopMoney"]["amount"]) for e in edges)
    return {"orders": len(edges), "total": total}


# ---------------------------------------------------------------- build

def build_day(day, today, src):
    """Return (title, description) for one day."""
    title_bits, lines = [], []

    wx = weather_for(day, src["weather"]) if src["weather"] else None
    if wx:
        bit = f"{wx['emoji']} {wx['hi']}°/{wx['lo']}°"
        if wx["rain_from"] is not None:
            bit += f" rain {hour_label(wx['rain_from'])}"
        title_bits.append(bit)
        line = f"{wx['emoji']} {wx['words']}, high {wx['hi']}°, low {wx['lo']}°"
        if wx["rain_from"] is not None:
            line += f", rain likely from {hour_label(wx['rain_from'])}"
        lines.append(line)
        lines.append(f"🌅 Sunrise {wx['sunrise']} · Sunset {wx['sunset']}")
        if wx["lo"] < CONFIG["frost_below_c"]:
            title_bits.append("❄️ Frost")
            lines.append(f"❄️ Frost likely (low {wx['lo']}°) – leave time to de-ice the van")
        if wx["gust"] >= CONFIG["site_alert_gust_mph"] or wx["rain_mm"] >= CONFIG["site_alert_rain_mm"]:
            why = []
            if wx["gust"] >= CONFIG["site_alert_gust_mph"]:
                why.append(f"gusts {wx['gust']}mph")
            if wx["rain_mm"] >= CONFIG["site_alert_rain_mm"]:
                why.append(f"{wx['rain_mm']:.0f}mm rain")
            title_bits.append("⚠️ Site alert")
            lines.append(f"⚠️ Site weather alert: {', '.join(why)}")

    when, bins = bin_note(day)
    if bins:
        title_bits.append(bins)
        lines.append(bins)

    bh = src["bank_holidays"] or {}
    if day.isoformat() in bh:
        title_bits.append(f"🎉 {bh[day.isoformat()]}")
        lines.append(f"🎉 Bank holiday: {bh[day.isoformat()]}")
    for ahead in range(1, 4):
        d2 = (day + dt.timedelta(days=ahead)).isoformat()
        if d2 in bh:
            lines.append(f"🎉 {bh[d2]} in {ahead} day{'s' if ahead > 1 else ''}")

    cc = clock_change_note(day)
    if cc:
        title_bits.append("🕐 Clocks change")
        lines.append(cc)

    for n in spurs_notes(day, src["spurs"] or []):
        title_bits.append(n.split(",")[0])
        lines.append(n)

    # Things that only make sense for today (live data)
    if day == today:
        if src["psl"] is not None:
            note = psl_note(day, src["psl"])
            if note:
                lines.append(note)
        if src["drive"] and day.weekday() < 5:
            lines.append(f"🚗 Tom: about {src['drive']} mins to the office if you leave at "
                         f"{CONFIG['leave_for_office_at']}")
        js = src["jontec"]
        if js and js["orders"] > 0:
            lines.append(f"🛒 JonTec: {js['orders']} order{'s' if js['orders'] != 1 else ''} "
                         f"yesterday, £{js['total']:.2f}")
            title_bits.append(f"🛒 {js['orders']} JonTec")

    # Frankie's commute: today and tomorrow (so the lunchtime run shows tomorrow's train)
    if day in (today, today + dt.timedelta(days=1)):
        kind = frankie_day_type(day, src["frankie"] or [])
        t, line = safe("frankie", lambda: frankie_note(day, kind), (None, None))
        if line:
            title_bits.append(t)
            lines.append(line)

    days_left, wed = wedding_notes(day)
    lines.extend(wed)
    if wed and days_left >= 0:
        title_bits.append(f"💍 {days_left}d" if days_left > 1 else wed[0])

    title = " · ".join(title_bits) or "Morning briefing"
    return title, "\n".join(lines)


def ics_escape(s):
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def fold(line):
    """Fold to 75 octets as the calendar standard requires."""
    out, cur = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > 74:
            out.append(cur.decode("utf-8"))
            cur = b" " + b
        else:
            cur += b
    out.append(cur.decode("utf-8"))
    return "\r\n".join(out)


def main():
    today = (dt.date.fromisoformat(os.environ["BRIEFING_TODAY"]) if os.environ.get("BRIEFING_TODAY")
             else dt.datetime.now(TZ).date())
    src = {
        "weather": safe("weather", get_weather),
        "bank_holidays": safe("bank holidays", get_bank_holidays, {}),
        "spurs": safe("spurs", get_spurs, []),
        "psl": safe("psl", get_psl_events),
        "drive": safe("drive", lambda: get_drive_minutes(today)),
        "jontec": safe("jontec", lambda: get_jontec_sales(today)),
        "frankie": safe("frankie calendar", get_frankie_events, []),
    }

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Tom//Skylight Briefing//EN",
           "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
           f"X-WR-CALNAME:{CONFIG['calendar_name']}", f"X-WR-TIMEZONE:{CONFIG['timezone']}",
           "REFRESH-INTERVAL;VALUE=DURATION:PT1H", "X-PUBLISHED-TTL:PT1H"]

    for offset in range(CONFIG["days_ahead"]):
        day = today + dt.timedelta(days=offset)
        title, desc = build_day(day, today, src)
        out += ["BEGIN:VEVENT",
                f"UID:briefing-{day:%Y%m%d}@skylight-briefing",
                f"DTSTAMP:{stamp}",
                f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
                f"DTEND;VALUE=DATE:{day + dt.timedelta(days=1):%Y%m%d}",
                fold(f"SUMMARY:{ics_escape(title)}"),
                fold(f"DESCRIPTION:{ics_escape(desc)}"),
                "TRANSP:TRANSPARENT",
                "END:VEVENT"]
        print(f"{day:%a %d %b}: {title}")
        for line in desc.splitlines():
            print(f"    {line}")

    out.append("END:VCALENDAR")
    dest = HERE / "public" / "briefing.ics"
    dest.parent.mkdir(exist_ok=True)
    dest.write_text("\r\n".join(out) + "\r\n", encoding="utf-8")
    print(f"\nWrote {dest}")


if __name__ == "__main__":
    main()
