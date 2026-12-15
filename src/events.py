"""Ereignis-Log: alles, was die Prognose bewegen kann, in einer Liste.

Die Einträge entstehen aus den vorhandenen Quellen und Logs (Testereignisse, NET-Verlauf, Sperrungen,
Checkliste, FAA, Flüge, Modellstände). Jeder Lauf hängt nur neue Einträge an data/log/events.jsonl an,
damit nichts verloren geht, wenn eine Quelle alte Einträge später ändert oder löscht.
Der erste Lauf trägt rückwirkend ab START nach; diese Einträge sind mit "backfill" markiert.
Aufruf von Hand: python3 src/events.py (schreibt nur das Ereignis-Log, rechnet keine Prognose)."""
import json
import re
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import model

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "data" / "log"
PATH = LOG / "events.jsonl"
START = "2026-08-01"
MON = ["Jan.", "Feb.", "März", "Apr.", "Mai", "Juni", "Juli", "Aug.", "Sept.", "Okt.", "Nov.", "Dez."]
PURPOSE = {"launch": "Start", "reentry": "Rückkehr des Ship", "space_ops": "Start oder Rückkehr", "test": "Bodentest",
           "ground_test": "Bodentests über mehrere Wochen", "open": "Zweck offen", "transport": "Transport"}


def read(name):
    path = LOG / f"{name}.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def fmt(s):
    x = model.d(s)
    return f"{x.day}. {MON[x.month - 1]} {x.year}"


def local_span(start, end):
    """Sperrfenster in Ortszeit Starbase."""
    tz = ZoneInfo("America/Chicago")
    a, b = (datetime.fromisoformat(x.replace("Z", "+00:00")).astimezone(tz) for x in (start, end))
    head = f"{a.day}. {MON[a.month - 1]} {a.year}, {a:%H:%M}"
    tail = f"{b:%H:%M}" if a.date() == b.date() else f"{b.day}. {MON[b.month - 1]}, {b:%H:%M}"
    return f"{head} bis {tail} Uhr Ortszeit"


def test_label(name):
    kind = model.classify(name)
    nr = re.search(r"#(\d+)", name)
    suffix = f" Nr. {nr.group(1)}" if nr else ""
    if kind == "cryo":
        return "Cryo-Test" + suffix
    if kind == "sf_single":
        return "Static Fire mit einem Triebwerk" + suffix
    if kind == "sf":
        engines = re.match(r"(\d+)-Engine", name)
        return "Static Fire" + (f" mit {engines.group(1)} Triebwerken" if engines else "") + suffix
    if kind == "wdr":
        return "Generalprobe (WDR)" + suffix
    if kind == "attempt":
        return "Startversuch abgebrochen" + suffix
    return name


def net_key(r):
    return f"net:{r['flight']}:{r['source']}:{r['seen'][:10]}:{r['net']}"


def faa_key(r):
    return f"faa:{r['date']}:{r['headline'][:60]}"


def test_key(vehicle, e):
    return f"test:{vehicle}:{e['name']}"


def vehicle_names():
    """Name je Fahrzeug und Stack wie in vehicles.json, dort hängen die Schlüssel der Testeinträge dran."""
    out = {}
    for v in json.loads((model.CACHE / "vehicles.json").read_text()).values():
        m = re.fullmatch(r"Booster (\d+)/Ship (\d+)", v["name"])
        key = (f"B{m.group(1)}", f"S{m.group(2)}") if m else model.short(v["name"])
        if key:
            out[key] = v["name"]
    return out


def data_keys(data):
    """Schlüssel aller Einträge, zu denen das Modell Daten hat; nur deren Wirkung lässt sich nachrechnen."""
    names = vehicle_names()
    keys = {f"flight:{f['n']}" for f in data.flights} | {net_key(r) for r in data.net + data.official_net if r["source"] != "Start-TFR"}
    keys |= {r["key"] for r in data.closures if r.get("key")} | {faa_key(r) for r in data.faa}
    for k, events in list(data.vehicles.items()) + list(data.stacks.items()):
        keys |= {test_key(names.get(k, k), e) for e in events}
    return keys


def _tfr_official(data, closures):
    """Start-TFRs als offizieller Termin, wie in model.Data._official_net."""
    by_seen = {}
    for r in closures:
        if r.get("source") == "FAA TFR" and r.get("kind") == "launch" and r.get("rule") == "91.143" and r["start"][:10] >= r["seen"][:10]:
            by_seen.setdefault(r["seen"][:10], []).append(r["start"][:10])
    rows = []
    for seen, starts in by_seen.items():
        flown = [f["n"] for f in data.flights if f["date"] < seen]
        rows.append({"flight": max(flown, default=0) + 1, "seen": seen, "net": min(starts), "source": "Start-TFR"})
    return rows


@contextmanager
def without(data, keys):
    """Die Daten ohne die Einträge mit diesen Schlüsseln, für die Rechnung „ohne diesen Eintrag“. Danach wie vorher."""
    keys = set(keys)
    saved = {a: getattr(data, a) for a in ("flights", "net", "official_net", "closures", "faa", "vehicles", "stacks")}
    try:
        if keys:
            names = vehicle_names()
            data.flights = [f for f in data.flights if f"flight:{f['n']}" not in keys]
            data.net = [r for r in data.net if net_key(r) not in keys]
            official = [r for r in data.official_net if r["source"] == "Start-TFR" or net_key(r) not in keys]
            if any(r.get("key") in keys and r.get("source") == "FAA TFR" for r in data.closures):
                official = [r for r in official if r["source"] != "Start-TFR"] + _tfr_official(data, [r for r in data.closures if r.get("key") not in keys])
                official.sort(key=lambda r: r["seen"])
            data.official_net = official
            data.closures = [r for r in data.closures if r.get("key") not in keys]
            data.faa = [r for r in data.faa if faa_key(r) not in keys]
            data.vehicles = {k: [e for e in v if test_key(names.get(k, k), e) not in keys] for k, v in data.vehicles.items()}
            data.stacks = {k: [e for e in v if test_key(names.get(k), e) not in keys] for k, v in data.stacks.items()}
        yield data
    finally:
        for a, v in saved.items():
            setattr(data, a, v)


def vehicle_flights(data, ahead=4):
    """Welcher Flug zu welchem Fahrzeug gehört: geflogene Flüge und die Zuordnung der nächsten."""
    rows = [(f["n"], f["booster"], f["ship"], f["date"]) for f in data.flights]
    nxt = data.flights[-1]["n"] + 1
    for n in range(nxt, nxt + ahead):
        b, s, _ = data.assignment(n)
        rows.append((n, b, s, None))
    return rows


def flight_of(rows, vehicle, day):
    """Erster Flug des Fahrzeugs am oder nach dem Testtag."""
    for n, b, s, flown in rows:
        if vehicle in (b, s) and (flown is None or flown >= day):
            return n
    return None


def collect(data, forecast_log=None):
    out = []

    def add(key, when, kind, text, source, flight=None, used=True, url=None):
        if when and when[:10] >= START:
            out.append({"key": key, "date": when, "kind": kind, "flight": flight, "text": text, "source": source, "used": used, "url": url})

    # Tests und Startversuche (NextSpaceflight); Starts selbst kommen aus der Flugliste
    vf = vehicle_flights(data)
    raw = json.loads((model.CACHE / "vehicles.json").read_text())
    for v in raw.values():
        name = v["name"]
        key_v = model.short(name)
        m = re.fullmatch(r"Booster (\d+)/Ship (\d+)", name)
        for e in v["events"]:
            kind = model.classify(e["name"])
            if not e.get("date") or kind == "flight" or e["date"][:10] > str(datetime.now(timezone.utc).date()):
                continue
            if m:
                flight = flight_of(vf, f"B{m.group(1)}", e["date"][:10])
            else:
                flight = flight_of(vf, key_v, e["date"][:10]) if key_v else None
            used = bool(key_v or m) and (kind == "cryo" or (kind in ("sf", "wdr") and e["status"] == 6))
            note = {7: ", teilweise", 8: ", fehlgeschlagen", 10: ", abgebrochen"}.get(e["status"], "") if kind != "attempt" else ""
            add(test_key(name, e), e["date"], "test", f"{name}: {test_label(e['name'])}{note}", "NextSpaceflight", flight, bool(used), e.get("url") or None)

    for f in data.flights:
        result = {"success": "Erfolg", "partial": "Teilerfolg", "failure": "Fehlschlag", "pending": "Ergebnis offen"}.get(f.get("outcome"), "")
        add(f"flight:{f['n']}", f.get("launched") or f["date"], "start", f"Start Flug {f['n']} ({f['booster']}/{f['ship']}, {f['pad']}){', ' + result if result else ''}",
            f.get("outcome_source") or "Wikipedia", f["n"])

    # NET-Verlauf: nur Änderungen je Flug und Quelle
    rows = [dict(r) for r in model.load("net_history")]
    wiki_path = model.CACHE / "wiki_net.json"
    if wiki_path.exists():
        for n, series in json.loads(wiki_path.read_text()).items():
            rows += [{"flight": int(n), "seen": r["seen"], "net": r["net"], "precision": r["precision"], "source": "Wikipedia-Historie"} for r in series]
    rows += [r for r in read("observations") if r.get("flight") and r.get("net")]
    rows += [{**r, "precision": "day", "official": True} for r in data.official_net if r["source"] != "Start-TFR"]
    rows.sort(key=lambda r: r["seen"])
    def net_text(net, precision):
        return fmt(net) if precision == "day" else f"{MON[model.d(net).month - 1]} {net[:4]} (nur Monat oder Quartal)"

    last = {}
    for r in rows:
        k = (r["flight"], r["source"])
        if k in last and last[k][0] == r["net"]:
            continue
        prev, last[k] = last.get(k), (r["net"], r.get("precision"))
        day = r.get("precision") == "day"
        text = f"Flug {r['flight']}: {'offizieller Termin' if r.get('official') else 'NET'} {net_text(r['net'], r.get('precision'))}" + (f", vorher {net_text(*prev)}" if prev else "")
        add(net_key(r), r["seen"], "net", text, r["source"], r["flight"], day)

    # Sperrungen: TFRs und Strandsperrungen ab Beginn des Sperrungs-Logs, davor die Anordnungen der Stadt
    closures = read("closures")
    for r in closures:
        span = local_span(r["start"], r["end"])
        if r["source"] == "FAA TFR":
            if r["kind"] == "other":
                continue
            launch = r["kind"] == "launch" and r.get("rule") == "91.143" and r["start"][:10] >= r["seen"][:10]
            add(r["key"], r["seen"], "sperrung", f"Neue TFR {r['id']} ({r.get('rule') or 'ohne Regel'}), {PURPOSE.get(r['kind'], r['kind'])}, {span}"
                + (", gilt als offizieller Starttermin" if launch else ""), "FAA", None, launch, "https://tfr.faa.gov/")
        else:
            what = "Sperrung Strand und Highway 4" if r["kind"] == "beach" else "Behinderung Highway 4 (meist Transport)"
            add(r["key"], r["seen"], "sperrung", f"{what} angekündigt{' (Ausweichtermin)' if r.get('label') == 'alternate' else ''}, {span}", "Stadt Starbase", None, False)
    first = min((r["seen"] for r in closures), default="9999")
    starbase = data._cache("starbase", {})
    for o in starbase.get("previous_orders", []):
        if o["date"] < first[:10]:
            add(f"order:{o['date']}:{o['url']}", o["date"], "sperrung", f"Sperranordnung der Stadt Starbase für Strand und Highway 4 am {fmt(o['date'])}", "Stadt Starbase", None, False, o["url"])

    # Checkliste von NextSpaceflight, je Flug und Tag zusammengefasst. Neue Punkte eines Flugs, die noch offen sind, sind kein Ereignis.
    state, groups = {}, {}
    for r in read("status_changes"):
        k = (r["flight"], r["item"])
        before = state.get(k)
        state[k] = r["confirmed"]
        if r.get("first_run") or (before is None and not r["confirmed"]):
            continue
        groups.setdefault((r["flight"], r["seen"], r["confirmed"]), []).append(r["item"])
    for (flight, seen, confirmed), items in groups.items():
        add(f"check:{flight}:{seen}:{confirmed}:{len(items)}:{items[0]}", seen, "checkliste",
            f"Flug {flight}, Checkliste {'bestätigt' if confirmed else 'wieder offen'}: " + "; ".join(items), "NextSpaceflight", flight, False)

    # FAA-Mitteilungen; offene Unfalluntersuchungen gehen in die Prognose ein
    for r in data.faa:
        add(faa_key(r), r["date"], "faa", r["headline"][:160], "FAA", r.get("flight"), r["kind"] in ("mishap_open", "mishap_closed"))

    # Modellstände aus dem Prognose-Log
    prev = None
    for e in forecast_log if forecast_log is not None else read("forecasts"):
        stand = (e["model_version"], e.get("model_hash"))
        if prev and stand != prev:
            text = f"Modell {e['model_version']}" + (" eingeführt" if e["model_version"] != prev[0] else ", geänderter Stand")
            add(f"model:{e['model_version']}:{e.get('model_hash')}", e["as_of"], "modell", text, "Prognose-Log")
        prev = stand
    return out


def record(data, forecast_log=None, now=None):
    """Hängt neue Ereignisse an das Log an und gibt das ganze Log zurück."""
    seen = (now or datetime.now(timezone.utc)).isoformat(timespec="minutes")
    rows = read("events")
    known = {r["key"] for r in rows}
    backfill = not PATH.exists()
    new = [r for r in collect(data, forecast_log) if r["key"] not in known]
    new.sort(key=lambda r: r["date"])
    with PATH.open("a") as handle:
        for r in new:
            row = {**r, "seen": seen, **({"backfill": True} if backfill else {})}
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            rows.append(row)
    return rows


if __name__ == "__main__":
    LOG.mkdir(parents=True, exist_ok=True)
    rows = record(model.Data())
    print(f"{len(rows)} Ereignisse im Log")
