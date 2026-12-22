"""Prognosemodell: nahe Flüge aus Fahrzeugstand und NET, ferne Jahre aus Szenarien."""
import heapq
import json
import math
import random
import re
import statistics
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANUAL = ROOT / "data" / "manual"
CACHE = ROOT / "data" / "cache"


def d(s):
    return date.fromisoformat(s[:10])


def load(name):
    return json.loads((MANUAL / f"{name}.json").read_text())


def short(name):
    m = re.fullmatch(r"(Booster|Ship) (\d+)", name)
    return f"{m.group(1)[0]}{m.group(2)}" if m else None


def classify(name):
    low = name.lower()
    if "cryogenic" in low:
        return "cryo"
    if "single" in low and "static" in low:
        return "sf_single"
    if "static fire" in low:
        return "sf"
    if "wet dress" in low:
        return "wdr"
    if "launch attempt" in low:
        return "attempt"
    if low.startswith("starship flight"):
        return "flight"
    return "other"


class Data:
    def __init__(self):
        self.cfg = load("assumptions")
        meta = load("flights")
        self.meta = meta
        self.flights = list(meta["flights"])
        self.license = {x["n"]: x for x in load("license")}
        self.vehicles, self.stacks = {}, {}
        raw = json.loads((CACHE / "vehicles.json").read_text())
        for v in raw.values():
            key = short(v["name"])
            if key:
                self.vehicles[key] = v["events"]
            else:
                m = re.fullmatch(r"Booster (\d+)/Ship (\d+)", v["name"])
                if m:
                    self.stacks[(f"B{m.group(1)}", f"S{m.group(2)}")] = v["events"]
        self.steps = self._cache("wiki_steps", {"steps": {}, "versions": {}})
        self.status = self._cache("status", None)
        self.faa = self._cache("faa", [])
        self._merge_new_flights()
        self.all_flights = list(self.flights)
        self.net = self._net_history()
        self.official_net = self._official_net()
        path = ROOT / "data" / "log" / "closures.jsonl"
        rows = [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
        # Strandsperrungen und Start-TFRs: Static Fire eines Boosters fällt in eine Strandsperrung ohne Start-TFR
        self.closures = [r for r in rows if r.get("kind") in ("beach", "launch")]

    @staticmethod
    def _cache(name, default):
        path = CACHE / f"{name}.json"
        return json.loads(path.read_text()) if path.exists() else default

    def version_of(self, ship):
        return self.steps["versions"].get(ship, "V3")

    def sf_windows(self, as_of):
        """Strandsperrungen ohne Start-TFR, die am Stichtag bekannt sind und nicht vor ihm liegen; früheste zuerst.

        Tag als Ortszeit Starbase (UTC − 6 Std.), in Tagen ab as_of."""
        known = [r for r in self.closures if r["seen"][:10] <= str(as_of)]
        launch = [r for r in known if r["kind"] == "launch" and r.get("start") and r.get("end")]
        out = set()
        for r in known:
            if r["kind"] != "beach" or any(t["start"] < r["end"] and t["end"] > r["start"] for t in launch):
                continue
            day = (datetime.fromisoformat(r["start"].replace("Z", "+00:00")) - timedelta(hours=6)).date()
            if day >= as_of:
                out.add((day - as_of).days)
        return sorted(out)

    def checklist_vehicles(self):
        """Fahrzeuge des nächsten Flugs stehen in den Punkten der Checkliste."""
        if not self.status:
            return None, None
        titles = " ".join(i["title"] for i in self.status["items"])
        b = re.search(r"Booster (\d+)", titles)
        s = re.search(r"Ship (\d+)", titles)
        return (f"B{b.group(1)}" if b else None), (f"S{s.group(1)}" if s else None)

    def license_cleared(self, n):
        if self.status and self.status["flight"] == n:
            return any(i["title"] == "Regulatory Approval" and i["confirmed"] for i in self.status["items"])
        return False

    def open_mishap(self):
        """Letzter geflogener Flug mit offener FAA-Untersuchung, sonst None."""
        opened = [r for r in self.faa if r["kind"] == "mishap_open" and r["flight"]]
        if not opened:
            return None
        last = opened[-1]
        closed = any(r["kind"] == "mishap_closed" and r["date"] >= last["date"] and (r["flight"] or 0) >= last["flight"] for r in self.faa)
        return None if closed else last

    def _merge_new_flights(self):
        """Neue Flüge erkennt das Programm selbst, in dieser Reihenfolge:
        1. NextSpaceflight, Ereignis „Starship Flight N“ des Stacks mit Ergebnis (6, 7, 8). Das Ergebnis schließt die Landung ein,
           steht aber oft erst viele Stunden nach dem Start fest.
        2. Launch Library (data/log/launches.jsonl): jeder Status nach dem Start („In Flight“, „Payload Deployed“, „Success“,
           „Partial Failure“, „Failure“, unbekannte nach der Startzeit) mit Startzeit.
           „Success“ heißt dort nur, dass der Aufstieg gelang; das Ergebnis gilt deshalb als vorläufig.
        3. NextSpaceflight mit Status 10 (ohne Ergebnis), wenn die Checkliste schon einen späteren Flug zeigt: „Starship Flight N“,
           sonst der letzte vergangene „Launch Attempt #N“ des Stacks, der in flights.json für den Flug steht."""
        known = {f["n"] for f in self.flights}
        found = {}
        nsf_pending = {}
        for (b, s), events in self.stacks.items():
            for e in events:
                m = re.fullmatch(r"Starship Flight (\d+)", e["name"])
                if not m or int(m.group(1)) in known:
                    continue
                n = int(m.group(1))
                pad = self.meta["upcoming"].get(str(n), {}).get("pad", e["location"].split(",")[0])
                row = {"n": n, "date": e["date"][:10], "launched": e["date"], "booster": b, "ship": s, "version": self.version_of(s), "pad": pad, "auto": True}
                if e["status"] in (6, 7, 8):
                    found[n] = {**row, "outcome": {6: "success", 7: "partial", 8: "failure"}[e["status"]], "outcome_source": "NextSpaceflight"}
                elif e["status"] == 10:
                    nsf_pending[n] = row
        for n, r in self._ll2_launches().items():
            if n in known or n in found or not r["result"]:
                continue
            up = self.meta["upcoming"].get(str(n), {})
            stack = nsf_pending.get(n, {})
            booster, ship = stack.get("booster") or up.get("booster"), stack.get("ship") or up.get("ship")
            if not (booster and ship):
                continue  # Ohne Fahrzeuge kann das Modell den Flug nicht einordnen; dann wartet es auf NextSpaceflight
            found[n] = {"n": n, "date": r["launched"][:10], "launched": r["launched"], "booster": booster, "ship": ship, "version": self.version_of(ship),
                        "pad": up.get("pad") or stack.get("pad", "Pad 2"), "outcome": "pending" if r["result"] == "in_flight" else r["result"],
                        "outcome_source": "Launch Library", "provisional": r["result"] == "success", "auto": True}
        checklist_flight = (self.status or {}).get("flight") or 0
        # NextSpaceflight benennt das Startereignis oft erst Stunden nach dem Start von „Launch Attempt #N“ in „Starship Flight N“ um.
        # Bei Flug 16 (21.12.2026) stand es nach dem Start noch so da. Zeigt die Checkliste schon einen späteren Flug, war der
        # letzte vergangene Startversuch des Stacks, der laut flights.json für Flug n vorgesehen ist, der Start.
        now = datetime.now(timezone.utc).isoformat()
        for n_str, up in self.meta["upcoming"].items():
            n = int(n_str)
            if n in known or n in found or n in nsf_pending or checklist_flight <= n:
                continue
            attempts = [e for e in self.stacks.get((up.get("booster"), up.get("ship")), [])
                        if classify(e["name"]) == "attempt" and e["status"] == 10 and e["date"] <= now]
            if attempts:
                e = attempts[-1]
                nsf_pending[n] = {"n": n, "date": e["date"][:10], "launched": e["date"], "booster": up["booster"], "ship": up["ship"],
                                  "version": self.version_of(up["ship"]), "pad": up.get("pad", e["location"].split(",")[0]), "auto": True}
        for n, row in nsf_pending.items():
            if n not in known and n not in found and checklist_flight > n:
                found[n] = {**row, "outcome": "pending", "outcome_source": "NextSpaceflight"}
        self.flights += found.values()
        self.flights.sort(key=lambda f: f["n"])

    @staticmethod
    def _ll2_launches():
        """Letzter Stand je Flug aus dem Startlog der Launch Library."""
        path = ROOT / "data" / "log" / "launches.jsonl"
        latest = {}
        if path.exists():
            for line in path.read_text().splitlines():
                r = json.loads(line)
                latest[r["flight"]] = r
        return latest

    def _net_history(self):
        rows = list(load("net_history"))
        path = CACHE / "wiki_net.json"
        if path.exists():
            for n, series in json.loads(path.read_text()).items():
                for r in series:
                    if r["precision"] == "day":
                        rows.append({"flight": int(n), "seen": r["seen"], "net": r["net"], "precision": "day", "source": "Wikipedia-Historie"})
        obs = ROOT / "data" / "log" / "observations.jsonl"
        if obs.exists():
            for line in obs.read_text().splitlines():
                r = json.loads(line)
                if r.get("precision") == "day" and r.get("flight"):
                    rows.append(r)
        rows.sort(key=lambda r: r["seen"])
        return rows

    def _official_net(self):
        """Offizielle Termine: SpaceX-Startseite, FAA-Betriebsplan (PLANNED LAUNCH) und Start-TFR nach 91.143.

        Sie kommen erst kurz vor dem Start und gelten deshalb mehr als NETs aus anderen Quellen. Eine TFR nennt keinen
        Flug; sie gehört zum nächsten noch nicht geflogenen Flug am Tag der Meldung."""
        rows = []
        logs = ROOT / "data" / "log"

        def read(name):
            path = logs / f"{name}.jsonl"
            return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []

        for r in read("spacex_targets"):
            for v in r["value"]:
                day = v.get("date") or (v.get("window_open") or "")[:10]
                if v.get("flight") and day:
                    rows.append({"flight": v["flight"], "seen": r["seen"][:10], "net": day, "source": "SpaceX"})
        for r in read("ops_plan"):
            for v in r["value"]:
                starts = [w["start"] for w in v.get("windows", []) if w.get("label") == "primary" and w.get("start")]
                if v.get("kind") == "launch" and v.get("flight") and starts:
                    rows.append({"flight": v["flight"], "seen": r["seen"][:10], "net": starts[0][:10], "source": "FAA-Betriebsplan"})
        by_seen = {}
        for r in read("closures"):
            if r.get("source") == "FAA TFR" and r.get("kind") == "launch" and r.get("rule") == "91.143" and r["start"][:10] >= r["seen"][:10]:
                by_seen.setdefault(r["seen"][:10], []).append(r["start"][:10])
        for seen, starts in by_seen.items():
            flown = [f["n"] for f in self.flights if f["date"] < seen]
            rows.append({"flight": max(flown, default=0) + 1, "seen": seen, "net": min(starts), "source": "Start-TFR"})
        rows.sort(key=lambda r: r["seen"])
        return rows

    def next_flight_number(self):
        return self.flights[-1]["n"] + 1

    def events(self, vehicle, as_of=None):
        out = self.vehicles.get(vehicle, [])
        return [e for e in out if as_of is None or d(e["date"]) <= as_of]

    def flight(self, n):
        return next((f for f in self.flights if f["n"] == n), None)

    def previous_flight_of(self, booster, before):
        hits = [f for f in self.flights if f["booster"] == booster and f["n"] < before]
        return hits[-1] if hits else None

    def assignment(self, n):
        """Zuordnung aus der Datei, sonst das nächste ungeflogene Fahrzeug je Baureihe."""
        f = next((x for x in self.all_flights if x["n"] == n), None)
        if f:
            return f["booster"], f["ship"], f["pad"]
        up = self.meta["upcoming"].get(str(n))
        if self.status and self.status["flight"] == n:
            b, s = self.checklist_vehicles()
            if b and s:
                return b, s, up["pad"] if up else "Pad 2"
        if up:
            return up["booster"], up["ship"], up["pad"]
        flown = {f["booster"] for f in self.all_flights} | {f["ship"] for f in self.all_flights}
        taken = {x for v in self.meta["upcoming"].values() for x in (v["booster"], v["ship"])}
        lost = set(self.meta.get("lost_vehicles", []))
        offset = n - max([int(k) for k in self.meta["upcoming"]] + [self.all_flights[-1]["n"]]) - 1

        def pick(prefix, floor):
            nums = sorted(int(v[1:]) for v in self.vehicles if v[0] == prefix)
            start = max(nums + [floor])
            used = flown | taken | lost
            free = [f"{prefix}{i}" for i in nums if i >= floor and f"{prefix}{i}" not in used]
            free += [f"{prefix}{start + i + 1}" for i in range(8)]
            return free[max(offset, 0)]

        return pick("B", 19), pick("S", 39), "Pad 2"

    def cryo_first(self, vehicle, as_of=None):
        hits = [e for e in self.events(vehicle, as_of) if classify(e["name"]) == "cryo"]
        return d(hits[0]["date"]) if hits else None

    def final_sf(self, vehicle, flight_n=None, as_of=None):
        """Letztes erfolgreiches Static Fire seit dem letzten Einsatz (status 6 = voll durchgeführt)."""
        hits = [e for e in self.events(vehicle, as_of) if classify(e["name"]) == "sf" and e["status"] == 6]
        if flight_n is not None:
            this = self.flight(flight_n)
            if this:
                hits = [e for e in hits if d(e["date"]) < d(this["date"])]
            prev = self.previous_flight_of(vehicle, flight_n)
            if prev:
                hits = [e for e in hits if d(e["date"]) > d(prev["date"])]
        return d(hits[-1]["date"]) if hits else None

    def last_wdr(self, booster, ship, as_of=None):
        """Letzte vollständige Generalprobe des Stacks bis zu einem Stichtag."""
        hits = [e for e in self.stacks.get((booster, ship), []) if classify(e["name"]) == "wdr" and e["status"] == 6 and (as_of is None or d(e["date"]) <= as_of)]
        return d(hits[-1]["date"]) if hits else None


def license_days(data, n):
    """Geschätzte Wartezeit auf die Lizenz eines Flugs in Tagen."""
    entry = data.license.get(n) or {}
    return ((entry.get("wait_min") or 0) + (entry.get("wait_max") or 0)) / 2


def line_version(data, vehicle):
    """Baureihe eines Fahrzeugs, auch für solche ohne Eintrag in der Fahrzeugliste."""
    known = data.steps["versions"].get(vehicle)
    if known:
        return known
    number = int(vehicle[1:])
    limits = (39, 33) if vehicle[0] == "S" else (18, 14)
    return "V3" if number >= limits[0] else "V2" if number >= limits[1] else "V1"


def test_spacing(data, vehicle, as_of, last_test):
    """Abstände eines Tests in der Baureihe des Fahrzeugs und die letzte bekannte Stelle.

    Der Abstand ab dem ersten Fahrzeug einer Baureihe zählt nicht, er ist vom Wechsel geprägt.
    """
    version = line_version(data, vehicle)
    known = sorted((int(v[1:]), c) for v in data.vehicles if v[0] == vehicle[0] and line_version(data, v) == version and (c := last_test(v)))
    steps = [(b[1] - a[1]).days for a, b in zip(known[1:], known[2:]) if b[1] > a[1]][-4:]
    return steps, known[-1] if known else None


def durations(data):
    """Dauer je Abschnitt für jedes Fahrzeug, das geflogen ist."""
    rows = []
    for f in data.flights:
        launch = d(f["date"])
        ship_sf = data.final_sf(f["ship"], f["n"])
        boost_sf = data.final_sf(f["booster"], f["n"])
        ship_cryo = data.cryo_first(f["ship"])
        boost_cryo = data.cryo_first(f["booster"]) if not data.previous_flight_of(f["booster"], f["n"]) else None
        last_sf = max([x for x in (ship_sf, boost_sf) if x], default=None)
        wdr = data.last_wdr(f["booster"], f["ship"], launch - timedelta(days=1))
        rows.append({
            "n": f["n"], "version": f["version"], "ship": f["ship"], "booster": f["booster"], "date": f["date"],
            "ship_cryo": str(ship_cryo) if ship_cryo else None, "ship_sf": str(ship_sf) if ship_sf else None,
            "booster_cryo": str(boost_cryo) if boost_cryo else None, "booster_sf": str(boost_sf) if boost_sf else None,
            "ship_cryo_sf": (ship_sf - ship_cryo).days if ship_sf and ship_cryo else None,
            "booster_cryo_sf": (boost_sf - boost_cryo).days if boost_sf and boost_cryo else None,
            "ship_sf_launch": (launch - ship_sf).days if ship_sf else None,
            "booster_sf_launch": (launch - boost_sf).days if boost_sf else None,
            "ship_cryo_launch": (launch - ship_cryo).days if ship_cryo else None,
            "last_sf_launch": (launch - last_sf).days if last_sf else None,
            "sf_launch_clean": (launch - last_sf).days - license_days(data, f["n"]) if last_sf else None,
            "wdr_launch": (launch - wdr).days if wdr else None,
            "limit": "Ship" if ship_sf and boost_sf and ship_sf >= boost_sf else "Booster",
        })
    return rows


def gaps(data):
    out = []
    for a, b in zip(data.flights, data.flights[1:]):
        gap = (d(b["date"]) - d(a["date"])).days
        reason = data.meta["gap_excluded"].get(str(b["n"]))
        recent = [g["gap"] for g in out if not g["excluded"]][-5:]
        # Die Regel gilt nur für neue Flüge; die bisherigen sind in flights.json von Hand eingeordnet
        is_new = b.get("auto", False)
        if is_new and not reason and a["outcome"] == "failure" and recent and gap > 2 * statistics.median(recent):
            reason = "Lange Pause nach Fehlschlag"
        if is_new and not reason and a["version"] != b["version"]:
            reason = "Versionswechsel"
        out.append({"n": b["n"], "gap": gap, "version": b["version"], "transition": a["version"] != b["version"], "excluded": reason})
    return out


def recency_weight(cfg, n, before):
    """Jüngere Flüge zählen stärker; das Gewicht halbiert sich alle paar Flüge."""
    return 0.5 ** ((before - n) / cfg["recency_half_life_flights"])


def weighted_pool(rows, field, cfg, before=None, ignore=()):
    pool = []
    ref = before if before is not None else max((r["n"] for r in rows), default=0) + 1
    for r in rows:
        if r[field] is None or (before is not None and r["n"] >= before) or r["n"] in ignore:
            continue
        pool.append((r[field], recency_weight(cfg, r["n"], ref)))
    return pool


def fit_curve(pool, jitter=0.18):
    """Glatte Kurve (log-normal) durch frühere Dauern, jüngere zählen stärker.

    Die Breite enthält den Zuschlag jitter, weil wenige Werte die Streuung sonst unterschätzen."""
    logs = [(math.log(max(v, 1.0)), w) for v, w in pool]
    total = sum(w for _, w in logs)
    mu = sum(x * w for x, w in logs) / total
    var = sum(w * (x - mu) ** 2 for x, w in logs) / total
    return mu, math.sqrt(var + jitter ** 2)


def curve_median(pool, minimum, jitter=0.18):
    """Median der Kurve, wenn nur Werte über minimum infrage kommen (wie draw_curve)."""
    mu, sigma = fit_curve(pool, jitter)
    if minimum <= 1:
        return math.exp(mu)
    standard = statistics.NormalDist()
    p0 = min(standard.cdf((math.log(minimum) - mu) / sigma), 0.999)
    return max(minimum, math.exp(mu + sigma * standard.inv_cdf((p0 + 1) / 2)))


def draw_curve(rng, pool, jitter=0.18, minimum=None):
    """Zieht eine Dauer aus der Kurve; mit minimum nur Werte darüber, weil so viel Zeit schon vergangen ist."""
    mu, sigma = fit_curve(pool, jitter)
    if minimum is None or minimum <= 1:
        return math.exp(mu + sigma * rng.gauss(0, 1))
    standard = statistics.NormalDist()
    p0 = min(standard.cdf((math.log(minimum) - mu) / sigma), 0.999)
    return max(minimum, math.exp(mu + sigma * standard.inv_cdf(rng.uniform(p0, 1))))


# Flüge, deren Abstand Static Fire→Start von Lizenz, Unfall oder Fahrzeugverlust geprägt ist
IGNORE_SF_LAUNCH = (1, 2, 3, 4, 5)
# Flüge 1 und 2: Der Abstand Generalprobe→Start war vor allem Warten auf die Lizenz
IGNORE_WDR_LAUNCH = (1, 2)
# Erster Flug einer Baureihe: Der Wechsel selbst soll bei späteren Flügen nicht als normale Dauer zählen
# (B19 und S39 bei Flug 12: erster V3-Stack, Inbetriebnahme von Pad 2 mit abgebrochenem Static Fire)
FIRST_OF_VERSION = (1, 7, 12)
# B16 (Flug 10) wartete nach dem Cryo-Test in der Reihe, weil Flug 9 mit dem wiederverwendeten B14 flog
IGNORE_BOOSTER_CRYO_SF = (10,)


def net_as_of(data, n, as_of):
    rows = [r for r in data.net if r["flight"] == n and d(r["seen"]) <= as_of]
    return rows[-1] if rows else None


def official_net_as_of(data, n, as_of):
    """Letzter offizieller Termin (SpaceX, FAA-Betriebsplan, Start-TFR), solange er nicht verstrichen ist."""
    rows = [r for r in data.official_net if r["flight"] == n and d(r["seen"]) <= as_of and d(r["net"]) >= as_of]
    return rows[-1] if rows else None


def net_min_after_sf(data, n, table):
    """Mindestabstand eines NET zum letzten Static Fire, damit es in die Rechnung eingeht.

    Fest eingestellt oder das bisher kürzeste Static Fire bis Start minus ein paar Tage Spielraum."""
    w = data.cfg["weights"]
    if w.get("net_after_sf_days") is not None:
        return w["net_after_sf_days"]
    values = [r["last_sf_launch"] for r in table if r["n"] < n and r["last_sf_launch"] is not None and r["n"] not in IGNORE_SF_LAUNCH + FIRST_OF_VERSION]
    return min(values) - w["net_after_sf_margin"] if values else 10


def credible_net_day(data, n, row, min_gap, as_of):
    """Termin, mit dem ein NET aus den übrigen Quellen in die Rechnung eingeht, sonst None.

    Es zählt erst, wenn beide Static Fires durch sind. Liegt es zu knapp danach, ist es überholt: Es zeigt dann nur noch,
    dass SpaceX bald starten will, und rückt auf letztes Static Fire plus Mindestabstand (oder wird verworfen)."""
    booster, ship, _ = data.assignment(n)
    sfs = [data.final_sf(ship, n, as_of), data.final_sf(booster, n, as_of)]
    if not all(sfs):
        return None
    earliest = max(sfs) + timedelta(days=min_gap)
    net = d(row["net"])
    if net >= earliest:
        return net
    return earliest if data.cfg["weights"]["net_early_mode"] == "shift" else None


def forecast_net(data, n, as_of, table):
    """NET für die Rechnung und ob es offiziell ist. Offizielle Termine verdrängen alle anderen."""
    official = official_net_as_of(data, n, as_of)
    if official:
        return official, True
    net = net_as_of(data, n, as_of)
    gap = net_min_after_sf(data, n, table)
    day = credible_net_day(data, n, net, gap, as_of) if net else None
    if day:
        return {**net, "net": str(day)}, False
    if net and data.cfg["weights"].get("net_before_sf") and d(net["net"]) >= as_of and any(data.final_sf(v, n, as_of) for v in data.assignment(n)[:2]):
        # Static Fire noch offen: Jede Simulation rückt das NET auf ihr eigenes Static Fire plus Mindestabstand
        return {**net, "pending_gap": gap}, False
    return None, False


NET_CASE_MAX_LEAD = 30


def net_cases(data, before, table):
    """Tägliche Stände früherer Flüge: An jedem Tag bis zum Start das NET, das die Prognose an diesem Tag genutzt hätte
    (offiziell, sonst ein glaubwürdiges aus den übrigen Quellen), mit Vorlauf und tatsächlichem Verzug (Modell 1.15).

    Gezählt werden Tage, nicht NET-Änderungen: Ein NET, das zehn Tage hielt, zählt bei jedem Vorlauf von 10 bis 0.
    NETs vor beiden Static Fires zählen nicht, so fallen veraltete Termine heraus. Start bis einen Tag vor dem NET
    gilt als pünktlich."""
    cache = data.__dict__.setdefault("_net_cases", {})
    if before not in cache:
        rows = []
        for f in data.flights:
            n = f["n"]
            if n >= before:
                continue
            launch = d(f["date"])
            seen = [d(r["seen"]) for r in data.net + data.official_net if r["flight"] == n]
            if not seen:
                continue
            gap = net_min_after_sf(data, n, table)
            day = max(min(seen), launch - timedelta(days=NET_CASE_MAX_LEAD))
            while day <= launch:
                official = official_net_as_of(data, n, day)
                if official:
                    net = d(official["net"])
                else:
                    row = net_as_of(data, n, day)
                    net = credible_net_day(data, n, row, gap, day) if row and row.get("precision", "day") == "day" else None
                if net and net >= day and (launch - net).days >= -1:
                    rows.append((n, (net - day).days, max((launch - net).days, 0)))
                day += timedelta(days=1)
        cache[before] = rows
    return cache[before]


def net_slip_curve(data, before, table):
    """Verzug gegenüber dem NET als Kurve über den Vorlauf statt als Topf ähnlicher Fälle (Modell 1.15).

    Anteil pünktlich: logistische Kurve über log(1 + Vorlauf). Verzug, wenn nicht pünktlich: log-normal, der Median
    wächst mit log(1 + Vorlauf). Jüngere Flüge zählen stärker. None, wenn es zu wenige Fälle gibt."""
    cache = data.__dict__.setdefault("_net_curve", {})
    if before in cache:
        return cache[before]
    cases = net_cases(data, before, table)
    xs = [(math.log(1 + lead), slip, recency_weight(data.cfg, n, before)) for n, lead, slip in cases]
    late = [(x, math.log(s), w) for x, s, w in xs if s > 0]
    if len(xs) < 10 or len(late) < 5 or len(late) == len(xs):
        cache[before] = None
        return None
    # Logistische Regression (Newton), mit schwacher Bremse gegen extreme Steigungen
    a = b = 0.0
    for _ in range(50):
        ga = gb = haa = hab = hbb = 0.0
        for x, s, w in xs:
            p = 1 / (1 + math.exp(-(a + b * x)))
            y = 1.0 if s == 0 else 0.0
            ga += w * (y - p); gb += w * (y - p) * x
            h = w * p * (1 - p)
            haa += h; hab += h * x; hbb += h * x * x
        gb -= 0.01 * b; hbb += 0.01
        det = haa * hbb - hab * hab
        if det <= 0:
            break
        da, db = (hbb * ga - hab * gb) / det, (haa * gb - hab * ga) / det
        a, b = a + da, b + db
        if abs(da) + abs(db) < 1e-9:
            break
    # Verzug, wenn nicht pünktlich: gewichtete Gerade log(Verzug) über log(1 + Vorlauf)
    total = sum(w for _, _, w in late)
    mx = sum(x * w for x, _, w in late) / total
    my = sum(y * w for _, y, w in late) / total
    sxx = sum(w * (x - mx) ** 2 for x, _, w in late)
    c1 = sum(w * (x - mx) * (y - my) for x, y, w in late) / sxx if sxx > 0 else 0.0
    c0 = my - c1 * mx
    var = sum(w * (y - c0 - c1 * x) ** 2 for x, y, w in late) / total
    cache[before] = {"a": a, "b": b, "c0": c0, "c1": c1, "sigma": math.sqrt(var + 0.1 ** 2), "cases": len(xs)}
    return cache[before]


def slip_on_time(curve, lead):
    return 1 / (1 + math.exp(-(curve["a"] + curve["b"] * math.log(1 + max(lead, 0)))))


def draw_slip(rng, curve, lead):
    """Verzug in Tagen gegenüber einem NET mit diesem Vorlauf: mit der Kurve pünktlich, sonst log-normal."""
    if rng.random() < slip_on_time(curve, lead):
        return 0.0
    x = math.log(1 + max(lead, 0))
    # Mindestens 0,6 Tage, damit „nicht pünktlich“ beim Runden nicht auf den NET-Tag fällt
    return max(0.6, math.exp(curve["c0"] + curve["c1"] * x + curve["sigma"] * rng.gauss(0, 1)))


def pad_opening(data, pad, as_of, rng):
    """Tage bis ein neuer Startplatz fertig ist: Plan verlängert um den Verzug kurzer Ankündigungen."""
    fleet = data.cfg["long_term"]["fleet"]
    plan = next((p for p in fleet["pads"] if p["name"] == pad and not p.get("active")), None)
    if not plan:
        return 1
    announced, target = d(plan["announced"]), d(plan["target"])
    return max(1, (announced - as_of).days + (target - announced).days * data.cfg["pad"]["short_slip_multiplier"] * math.exp(rng.gauss(0, fleet["pad_slip_sigma"])))


def sample_later_flight(data, n, as_of, rng, table, pad, pad_used):
    """Ein Starttermin für Flüge nach dem nächsten: aus dem Testfortschritt, unabhängig von Startverzögerungen davor.

    Maßgeblich ist der letzte Test des Ships: Static Fire, sonst Cryo-Test. Ohne Test folgt es dem Static-Fire-Takt
    der Baureihe, gezählt ab dem letzten Ship mit echtem oder geschätztem Static Fire, sonst dem Cryo-Takt. Ein früherer Flug blockiert nur denselben Startplatz.
    """
    cfg = data.cfg
    booster, ship, _ = data.assignment(n)
    sf_pool = weighted_pool(table, "sf_launch_clean", cfg, n, IGNORE_SF_LAUNCH + FIRST_OF_VERSION) or weighted_pool(table, "sf_launch_clean", cfg, n) or [(30, 1)]
    cryo_pool = weighted_pool(table, "ship_cryo_launch", cfg, n, tuple(range(1, 7)) + FIRST_OF_VERSION) or weighted_pool(table, "ship_cryo_launch", cfg, n, tuple(range(1, 7))) or [(80, 1)]

    def after(base, pool):
        # Schon verstrichene Tage kommen nicht mehr infrage
        return base + draw_curve(rng, pool, minimum=1 - base)

    def from_cadence(steps, anchor, pool, anchor_days=None):
        count = max(1, int(ship[1:]) - anchor[0])
        base = (anchor[1] - as_of).days if anchor_days is None else anchor_days
        return after(base + sum(draw_curve(rng, [(x, 1) for x in steps], .15) for _ in range(count)), pool)

    def projected_sf_anchor(anchor):
        """Letztes Ship vor diesem mit echtem oder geschätztem Static Fire, in Tagen ab as_of.

        Ships der Baureihe, die schon den Cryo-Test hatten, aber noch kein Static Fire, bekommen ein geschätztes
        Static Fire aus dem Abstand Cryo bis Static Fire. Der Takt beginnt dann erst bei ihnen, nicht beim letzten
        echten Static Fire. Die Reihenfolge der Ships bleibt erhalten.
        """
        cryo_sf_pool = weighted_pool(table, "ship_cryo_sf", cfg, n, tuple(range(1, 7)) + FIRST_OF_VERSION) or [(55, 1)]
        version, number, days = line_version(data, ship), anchor[0], (anchor[1] - as_of).days
        tested = sorted((int(v[1:]), c) for v in data.vehicles if v[0] == "S" and line_version(data, v) == version
                        and anchor[0] < int(v[1:]) < int(ship[1:]) and (c := data.cryo_first(v, as_of)) and not data.final_sf(v, None, as_of))
        for k, cryo in tested:
            projected = after((cryo - as_of).days, cryo_sf_pool)
            number, days = k, max(projected, days)
        return (number, anchor[1]), days

    ship_sf, booster_sf = data.final_sf(ship, n, as_of), data.final_sf(booster, n, as_of)
    wdr = data.last_wdr(booster, ship, as_of)
    wdr_pool = weighted_pool(table, "wdr_launch", cfg, n, IGNORE_WDR_LAUNCH) if wdr else None
    if wdr_pool:
        result = after((wdr - as_of).days, wdr_pool)
    elif ship_sf:
        # Der Abstand gilt für den Flug: ein Zug ab dem späteren Static Fire, Booster warten sonst oft lange fertig
        result = after((max(x for x in (ship_sf, booster_sf) if x) - as_of).days, sf_pool)
    elif data.previous_flight_of(ship, n):
        result = after(reuse_ready(data, rng, d(data.previous_flight_of(ship, n)["date"]), as_of), sf_pool)
    elif data.cryo_first(ship, as_of):
        result = after((data.cryo_first(ship, as_of) - as_of).days, cryo_pool)
    else:
        steps, anchor = test_spacing(data, ship, as_of, lambda v: data.final_sf(v, None, as_of))
        if len(steps) >= 2 and anchor:
            anchor, anchor_days = projected_sf_anchor(anchor)
            result = from_cadence(steps, anchor, sf_pool, anchor_days)
        else:
            steps, anchor = test_spacing(data, ship, as_of, lambda v: data.cryo_first(v, as_of))
            result = from_cadence(steps or [60], anchor, cryo_pool) if anchor else after(60, cryo_pool)
    if pad is None:
        return max(result, 1)  # Startplatz wählt forecast_near
    # Ein neuer Startplatz ist eine Bedingung und keine Zusatzdauer: Es wartet nur, wer vor ihm fertig wäre
    floor = pad_used[pad] + cfg["pad"]["same_pad_floor_days"] if pad in pad_used else pad_opening(data, pad, as_of, rng)
    return max(result, floor, 1)


def reuse_ready(data, rng, prev_flight_day, as_of):
    """Tage ab as_of, bis ein wiederverwendetes Fahrzeug wieder bereit ist: Kurve durch die angenommenen Wartungszeiten.

    Schon verstrichene Tage seit dem letzten Flug kommen nicht mehr infrage."""
    pool = [(x, 1) for x in data.cfg["reuse_turnaround_days"]]
    elapsed = (as_of - prev_flight_day).days
    return max(1.0, draw_curve(rng, pool, minimum=elapsed + 1) - elapsed)


def cadence_share(data, n, as_of, booster, ship):
    """Anteil des Flugabstands: mit jedem fertigen Static Fire sagt der Fahrzeugstand mehr."""
    done = sum(bool(data.final_sf(v, n, as_of)) for v in (booster, ship))
    return data.cfg["cadence_share"][done] if done < 2 else 0.0


def sample_flight(data, n, as_of, rng, table, prev_sample=None, gap_pool=None, net=None, slip_curve=None):
    """Ein simulierter Starttermin als Tage ab as_of (ohne schweren Zwischenfall).

    Standardmäßig aus dem Fahrzeugstand, mit net aus dem NET plus Verzug aus der Kurve (slip_curve).
    """
    cfg = data.cfg
    booster, ship, pad = data.assignment(n)
    last = [f for f in data.flights if d(f["date"]) <= as_of]
    prior = (d(last[-1]["date"]) - as_of).days if last else -120
    before = n
    sfl = weighted_pool(table, "last_sf_launch", cfg, before, IGNORE_SF_LAUNCH + FIRST_OF_VERSION) or weighted_pool(table, "last_sf_launch", cfg, before) or [(30, 1)]
    modern = tuple(range(1, 7)) + FIRST_OF_VERSION
    ship_c = weighted_pool(table, "ship_cryo_sf", cfg, before, modern) or weighted_pool(table, "ship_cryo_sf", cfg, before) or [(55, 1)]
    boost_c = weighted_pool(table, "booster_cryo_sf", cfg, before, modern + IGNORE_BOOSTER_CRYO_SF) or weighted_pool(table, "booster_cryo_sf", cfg, before) or [(45, 1)]

    def ready(vehicle, pool):
        sf = data.final_sf(vehicle, n, as_of)
        if sf:
            return (sf - as_of).days
        cryo = data.cryo_first(vehicle, as_of)
        prev_use = data.previous_flight_of(vehicle, n)
        if prev_use and not sf:
            return reuse_ready(data, rng, d(prev_use["date"]), as_of)
        if cryo and not prev_use:
            return pending_sf(vehicle, cryo, pool)
        # Noch kein Cryo-Test: Stacking-Ende bis Cryo dauerte zuletzt rund zwei bis fünf Wochen
        return draw_curve(rng, pool) + rng.uniform(*cfg["before_cryo_days"])

    def pending_sf(vehicle, cryo, pool):
        """Static Fire nach dem Cryo-Test noch offen: Tage ab as_of (Regeln vom 10.12.2026, nur nächster Flug)."""
        rules = cfg["next_sf"]
        elapsed = (as_of - cryo).days

        def by_curve():
            # Nur Dauern, die länger sind als die seit dem Cryo-Test schon vergangene Zeit
            remaining = draw_curve(rng, pool, minimum=elapsed + 1) - elapsed
            if elapsed > max(v for v, _ in pool):
                # Länger als jeder frühere Abstand: Die Kurve sagt dann jeden Tag „in etwa fünf Tagen“, und die
                # Prognose rutscht täglich. Stattdessen Median in overdue_median_days Tagen, Streuung wie bisher.
                remaining += rules["overdue_median_days"] - (curve_median(pool, elapsed + 1) - elapsed)
            return max(1.0, remaining)

        # Booster, dessen Ship schon fertig ist: Das Static Fire liegt in der nächsten Strandsperrung
        # (Hauptfenster, dann Ausweichtermin); sonst Abbruch und weiter wie ohne Sperrung, aber erst danach
        windows = data.sf_windows(as_of) if vehicle == booster and data.final_sf(ship, n, as_of) else []
        if windows:
            u, total = rng.random(), 0.0
            for share, day in zip(rules["closure_shares"], windows):
                total += share
                if u < total:
                    return float(day)
            return max(by_curve(), windows[min(len(windows), len(rules["closure_shares"])) - 1] + 1.0)
        return by_curve()

    def after(base, pool):
        """Zieht den Abstand bis zum Start; schon verstrichene Tage kommen nicht mehr infrage."""
        return base + draw_curve(rng, pool, minimum=1 - base)

    # Nach der Generalprobe zählt der Abstand ab dort, davor der ab dem Static Fire
    wdr = data.last_wdr(booster, ship, as_of)
    wdr_pool = weighted_pool(table, "wdr_launch", cfg, before, IGNORE_WDR_LAUNCH) if wdr else None
    if wdr_pool:
        pipeline = after((wdr - as_of).days, wdr_pool)
    else:
        sf_sample = max(ready(ship, ship_c), ready(booster, boost_c))
        pipeline = after(sf_sample, sfl)

    # Solange ein Fahrzeug nicht fertig getestet ist, sagt auch der Flugabstand etwas; mit jedem Static Fire weniger
    this_flight = next((f for f in data.all_flights if f["n"] == n), None)
    same_version = not last or (this_flight["version"] if this_flight else data.version_of(ship)) == last[-1]["version"]
    if not wdr_pool and same_version and gap_pool and rng.random() < cadence_share(data, n, as_of, booster, ship):
        start = prev_sample if prev_sample is not None else prior
        pipeline = start + draw_curve(rng, gap_pool, 0.2, minimum=1 - start)

    # Keine Wartezeit auf die Lizenz: Sie kam fast immer rechtzeitig (Entscheidung vom 16.11.2026)
    mishap = data.open_mishap()
    if mishap and n == (last[-1]["n"] + 1 if last else n) and d(mishap["date"]) <= as_of:
        median_days, sigma = cfg["open_mishap_days"]
        pipeline += rng.lognormvariate(math.log(median_days), sigma)

    # Kein Zuschlag für einen neuen Startplatz: LC-39A gilt als rechtzeitig fertig (Entscheidung vom 16.11.2026)
    is_new_pad = pad == "LC-39A" and not any(f["pad"] == "LC-39A" for f in last)

    floor = prior + cfg["pad"]["same_pad_floor_days"] if not is_new_pad else 1
    pipeline = max(pipeline, floor)

    result, earliest = pipeline, 1.0
    if net and slip_curve:
        lead = (d(net["net"]) - as_of).days
        if net.get("pending_gap") is not None and not wdr_pool:
            lead = max(lead, sf_sample + net["pending_gap"])
        # Ist das NET heute, ist auch ein Start heute möglich, solange er nicht in den Daten steht (Modell 1.15)
        earliest = 0.0 if lead <= 0 else 1.0
        result = max(lead + draw_slip(rng, slip_curve, lead), floor if floor > 1 else earliest)
    if prev_sample is not None:
        result = max(result, prev_sample + 1)
    return max(result, earliest)


def summarize(samples, as_of):
    s = sorted(samples)
    q = lambda p: s[min(len(s) - 1, int(p * len(s)))]
    hist = {}
    for x in s:
        hist[int(round(x))] = hist.get(int(round(x)), 0) + 1
    # Glättungsbreite wächst mit der Unsicherheit, sonst gewinnt bei breiten Verteilungen ein Zufallsgipfel
    width = max(3, int((q(.75) - q(.25)) / 6))
    kernel = [(k, width + 1 - abs(k)) for k in range(-width, width + 1)]
    norm = sum(w for _, w in kernel)
    best, best_score = int(round(q(0.5))), -1.0
    for day in range(int(s[0]), int(s[-1]) + 1):
        score = sum(hist.get(day + k, 0) * w for k, w in kernel)
        if score > best_score:
            best, best_score = day, score
    on_day = best_score / norm / len(s)
    to_date = lambda x: str(as_of + timedelta(days=round(x)))
    return {"mode": to_date(best), "mode_probability": round(on_day, 3), "p10": to_date(q(.1)), "p25": to_date(q(.25)),
            "p50": to_date(q(.5)), "p75": to_date(q(.75)), "p90": to_date(q(.9))}


def month_probabilities(samples, as_of, count=8):
    out, seen = [], date(as_of.year, as_of.month, 1)
    for _ in range(count):
        nxt = date(seen.year + (seen.month == 12), seen.month % 12 + 1, 1)
        cutoff = (nxt - as_of).days
        out.append({"month": seen.strftime("%Y-%m"), "p": round(sum(1 for x in samples if x < cutoff) / len(samples), 3)})
        seen = nxt
    return out


def log_curve(samples):
    """Beschreibt simulierte Tage als Glockenkurve auf logarithmischer Skala: Median und Breite."""
    logs = sorted(math.log(max(x, .5)) for x in samples)
    at = lambda p: logs[int(p * len(logs))]
    return at(.5), max((at(.84) - at(.16)) / 2, .03)


def day_curve(samples):
    """Beschreibt simulierte Tage als Glockenkurve in Tagen: Median, Breite nach links und nach rechts."""
    ordered = sorted(samples)
    at = lambda p: ordered[int(p * len(ordered))]
    return at(.5), max(at(.5) - at(.16), 1.0), max(at(.84) - at(.5), 1.0)


def forecast_near(data, as_of, count=4, sims=None, seed=1):
    sims = sims or data.cfg["simulations"]
    rng = random.Random(seed)
    table = durations(data)
    first = max([f["n"] for f in data.flights if d(f["date"]) <= as_of], default=0) + 1
    numbers = list(range(first, first + count))
    gap_pool = [(g["gap"], recency_weight(data.cfg, g["n"], first)) for g in gaps(data) if not g["excluded"] and not g["transition"] and g["n"] < first]
    weights = data.cfg["weights"]
    standard = statistics.NormalDist()
    flown_pads = {f["pad"]: (d(f["date"]) - as_of).days for f in data.flights if d(f["date"]) <= as_of}
    pad_state = [dict(flown_pads) for _ in range(sims)]
    last_pad = max((f for f in data.flights if d(f["date"]) <= as_of), key=lambda f: d(f["date"]), default=None)
    candidates = sorted({data.assignment(n)[2] for n in numbers} | ({last_pad["pad"]} if last_pad else set()))
    columns, prevs = [], [None] * sims
    for i, n in enumerate(numbers):
        booster, ship, pad = data.assignment(n)
        # Frühester Termin: offizieller Termin, sonst das neueste NET aus jeder Quelle
        net = official_net_as_of(data, n, as_of) or net_as_of(data, n, as_of)
        lead = (d(net["net"]) - as_of).days if net else None
        pads = [pad] * sims
        if i == 0:
            # Nächster Flug: Stand-Kurve, kurz vor dem Start mit einem glaubwürdigen NET verrechnet
            stand = [sample_flight(data, n, as_of, rng, table, p, gap_pool) for p in prevs]
            # In Tagen + 1, damit auch „heute“ (0) auf der log-Skala darstellbar ist (Modell 1.15)
            mu, sigma = log_curve([x + 1 for x in stand])
            used, official = forecast_net(data, n, as_of, table)
            used_lead = (d(used["net"]) - as_of).days if used else None
            slip_curve = net_slip_curve(data, n, table) if used else None
            if used and 0 <= used_lead <= weights["near_lead_days"] and slip_curve:
                net_samples = [sample_flight(data, n, as_of, rng, table, p, gap_pool, net=used, slip_curve=slip_curve) for p in prevs]
                net_mu, net_sigma = log_curve([x + 1 for x in net_samples])
                weight = weights["official_net_weight"] if official else weights.get("net_pending_weight", weights["net_weight"]) if used.get("pending_gap") is not None else weights["net_weight"]
                a, b = 1 / sigma ** 2, weight / net_sigma ** 2
                mu, sigma = (a * mu + b * net_mu) / (a + b), (a * sigma + b * net_sigma) / (a + b)
            curve = lambda z, mu=mu, sigma=sigma: math.exp(mu + sigma * z) - 1
        else:
            # Spätere Flüge: Testfortschritt in Tagen, damit sich Verzögerungen nicht aufaddieren
            # SpaceX nimmt den Startplatz, der zuerst frei ist: zuletzt genutzt, sonst ein neuer, sobald er fertig ist
            stand = []
            for k in range(sims):
                ready = sample_later_flight(data, n, as_of, rng, table, None, pad_state[k])
                floors = {c: pad_state[k][c] + data.cfg["pad"]["same_pad_floor_days"] if c in pad_state[k] else pad_opening(data, c, as_of, rng) for c in candidates}
                pads[k] = min(floors, key=floors.get)
                stand.append(max(ready, floors[pads[k]], 1))
            mid, left, right = day_curve(stand)
            curve = lambda z, mid=mid, left=left, right=right: mid + z * (left if z < 0 else right)
        # Glatte Kurve statt der wenigen früheren Abstände; die Reihenfolge bleibt, damit Folgeflüge zusammenhängen
        values = [0.0] * sims
        # Nächster Flug mit NET heute: Start heute möglich, solange er nicht in den Daten steht (Modell 1.15)
        earliest = 0.0 if i == 0 and lead == 0 else 1.0
        for rank, index in enumerate(sorted(range(sims), key=stand.__getitem__)):
            value = curve(standard.inv_cdf((rank + .5) / sims))
            # Wer früher fertig wäre, wartet auf das NET; ein überholtes NET wirkt nicht
            if lead is not None and lead >= 0:
                value = max(value, lead)
            if prevs[index] is not None:
                value = max(value, prevs[index] + 1)
            values[index] = max(value, earliest)
            pad_state[index][pads[index]] = values[index]
        columns.append(values)
        prevs = values
    all_runs = [list(run) for run in zip(*columns)]
    out = []
    for i, n in enumerate(numbers):
        samples = [r[i] for r in all_runs]
        booster, ship, pad = data.assignment(n)
        out.append({"n": n, "booster": booster, "ship": ship, "pad": pad, **summarize(samples, as_of), "months": month_probabilities(samples, as_of)})
    return out, all_runs, numbers


def interpolate(points, x):
    """Linear zwischen Stützstellen [[x, y], ...], außerhalb der erste bzw. letzte Wert."""
    if x <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return points[-1][1]


def production_pool(data, as_of, prefix="S"):
    """Abstände zwischen den ersten Cryo-Tests neuer Fahrzeuge der aktuellen Baureihe, jüngere zählen stärker."""
    named = [v for v in data.vehicles if re.fullmatch(rf"{prefix}\d+", v) and data.cryo_first(v, as_of)]
    latest = max(named, key=lambda v: data.cryo_first(v, as_of), default=None)
    if not latest:
        return [(60, 1)]
    version = line_version(data, latest)
    firsts = sorted(data.cryo_first(v, as_of) for v in named if line_version(data, v) == version)
    steps = [(b - a).days for a, b in zip(firsts, firsts[1:]) if b > a][-6:]
    half = data.cfg["recency_half_life_flights"]
    return [(x, 0.5 ** ((len(steps) - 1 - i) / half)) for i, x in enumerate(steps)] or [(60, 1)]


def production_rate(data, as_of, prefix="S"):
    """Neue Fahrzeuge pro Jahr: Median der Kurve durch die Abstände zwischen den ersten Cryo-Tests."""
    mu, _ = fit_curve(production_pool(data, as_of, prefix), 0)
    return round(365 / math.exp(mu), 1)


def target_rate_fn(cfg, multiplier, start):
    announced = date(2026, 10, 20)
    weekly = announced + timedelta(days=multiplier * (date(2027, 3, 31) - announced).days)
    twice = announced + timedelta(days=multiplier * (date(2027, 12, 31) - announced).days)

    def rate(day):
        if day <= start:
            return 6.0
        if day <= weekly:
            t = (day - start).days / max(1, (weekly - start).days)
            return math.exp(math.log(6) + t * (math.log(52) - math.log(6)))
        if day <= twice:
            t = (day - weekly).days / max(1, (twice - weekly).days)
            return math.exp(math.log(52) + t * (math.log(104) - math.log(52)))
        return 104 * 1.15 ** ((day - twice).days / 365)
    return rate


def reflights(data, stage, as_of):
    """Bisherige Wiederholungsflüge einer Stufe, je mit Datum, Tagen seit dem letzten Flug und Baureihe."""
    last, out = {}, []
    for f in data.flights:
        day = d(f["date"])
        if day > as_of:
            continue
        vehicle = f[stage]
        if vehicle in last:
            out.append({"date": day, "days": (day - last[vehicle]).days, "version": f["version"]})
        last[vehicle] = day
    return out


def growth_path(mean, year_sigma, rng):
    """Wachstumsfaktor ab heute: ein schwach streuendes mittleres Wachstum, darum schwankt jedes Jahr für sich.

    Die Schwankung eines Jahres trägt sich nicht ins nächste fort, sonst würde ein einzelnes schwaches Jahr bis 2032
    alles nach unten ziehen."""
    noise = {}

    def factor(days):
        year = int(max(days, 0) // 365)
        if year not in noise:
            noise[year] = math.exp(rng.gauss(0, year_sigma))
        return mean ** (max(days, 0) / 365) * noise[year]
    return factor


def sample_fleet(data, as_of, rng, near_vehicles):
    """Zieht die unsicheren Werte des Flottenmodells einmal je Simulation."""
    lt = data.cfg["long_term"]
    fc = lt["fleet"]
    table = durations(data)
    before = data.next_flight_number()
    modern = tuple(range(1, 7)) + FIRST_OF_VERSION
    offset = lambda day: (day - as_of).days
    sf_launch = weighted_pool(table, "last_sf_launch", data.cfg, before, IGNORE_SF_LAUNCH + FIRST_OF_VERSION) or [(20, 1)]
    stages = {}
    for stage, c in fc["stages"].items():
        prefix = "S" if stage == "ship" else "B"
        history = reflights(data, stage, as_of)
        v3 = [r for r in history if r["version"] == "V3"]
        # Echte Flüge ersetzen die Annahmen; der erste Reflug der Baureihe V3 setzt den Startpunkt
        # Start der Wiederverwendung: von Markus festgelegt (reuse_start), ohne Verzugsfaktor
        start = offset(v3[0]["date"]) if v3 else max(0.0, offset(d(c["reuse_start"])))
        first = statistics.median(r["days"] for r in history[-3:]) if history else c["first_turnaround_days"]
        # Fertigung: weiter im Takt der Cryo-Tests ab dem letzten getesteten Fahrzeug
        tested = [(int(v[1:]), data.cryo_first(v, as_of)) for v in data.vehicles if re.fullmatch(rf"{prefix}\d+", v) and data.cryo_first(v, as_of)]
        last_number, last_cryo = max(tested, key=lambda x: x[1]) if tested else (0, as_of)
        used = max([int(v[1:]) for v in near_vehicles[stage]] + [last_number])
        waiting = sorted(offset(c2) for k, c2 in tested if k > used)
        cryo_sf = weighted_pool(table, f"{stage}_cryo_sf", data.cfg, before, modern + (IGNORE_BOOSTER_CRYO_SF if stage == "booster" else ())) or [(50, 1)]
        stages[stage] = {"start": start, "first_turnaround": first * math.exp(rng.gauss(0, .3)), "min_turnaround": c["min_turnaround_days"],
                         "recovery": math.exp(rng.gauss(0, .08)), "life": max(2, round(c["service_life_flights"] * math.exp(rng.gauss(0, .35)))),
                         "cadence": fit_curve(production_pool(data, as_of, prefix), fc["cadence_jitter"]), "last_cryo": offset(last_cryo),
                         "skip": used - last_number, "waiting": waiting, "cryo_sf": fit_curve(cryo_sf)}
    slip = math.exp(rng.gauss(0, fc["pad_slip_sigma"]))
    pads = []
    for p in fc["pads"]:
        opens = None if p.get("active") else offset(d(p["announced"])) + (d(p["target"]) - d(p["announced"])).days * lt["slip_multiplier"] * slip
        pads.append({"name": p["name"], "site": p["site"], "opens": None if opens is None else max(0.0, opens)})
    # Fabrikstandorte: Obergrenze für Fahrzeuge in Benutzung je Stufe; neue Standorte nach Plan, verlängert wie die Startplätze
    factories = []
    for f in fc["factories"]:
        opens = None if f.get("active") else max(0.0, offset(d(f["announced"])) + (d(f["target"]) - d(f["announced"])).days * lt["slip_multiplier"] * math.exp(rng.gauss(0, fc["pad_slip_sigma"])))
        factories.append({"name": f["name"], "cap": f["cap"], "opens": opens})
    growth = growth_path(fc["production_growth"] * math.exp(rng.gauss(0, fc["production_growth_sigma"])), lt["year_sigma"], rng)
    learning = min(1.0, fc["pipeline_learning"] * math.exp(rng.gauss(0, fc["pipeline_learning_sigma"])))
    return {"stages": stages, "pads": pads, "factories": factories, "growth": growth, "learning": fc["turnaround_learning"] * math.exp(rng.gauss(0, .08)),
            "pipeline_learning": learning, "sf_launch": fit_curve(sf_launch)}


class Fleet:
    """Jeder Flug braucht einen Booster, ein Ship und einen freien Startplatz.

    Neue Fahrzeuge kommen im Takt der Cryo-Tests, der mit der Fertigung schneller wird, und brauchen danach wie bei
    den nahen Flügen Cryo-Test bis Static Fire und Static Fire bis Start. Diese Dauern werden jedes Jahr etwas kürzer."""

    def __init__(self, data, params, rng):
        self.params, self.rng = params, rng
        self.fc = data.cfg["long_term"]["fleet"]
        self.base_gap = data.cfg["pad"]["same_pad_floor_days"]
        self.stock = {"ship": [], "booster": []}
        self.blocked, self.next_build, self.skip = {}, {}, {}
        for stage, c in params["stages"].items():
            # Schon getestete Fahrzeuge, die keiner der nahen Flüge braucht, stehen als Erste bereit
            for cryo in c["waiting"]:
                heapq.heappush(self.stock[stage], (cryo + self._latency(stage, cryo), 0))
            self.skip[stage] = c["skip"]
            self.next_build[stage] = c["last_cryo"] + self._interval(stage, c["last_cryo"])

    def _interval(self, stage, day):
        mu, sigma = self.params["stages"][stage]["cadence"]
        return math.exp(mu + sigma * self.rng.gauss(0, 1)) / self.params["growth"](day)

    def _latency(self, stage, cryo):
        """Cryo-Test bis Static Fire und Static Fire bis Start, mit den Jahren kürzer."""
        shrink = max(self.fc["pipeline_floor"], self.params["pipeline_learning"] ** (max(cryo, 0) / 365))
        days = 0.0
        for mu, sigma in (self.params["stages"][stage]["cryo_sf"], self.params["sf_launch"]):
            days += math.exp(mu + sigma * self.rng.gauss(0, 1))
        return days * shrink

    def _cap(self, day):
        """Wie viele Fahrzeuge je Stufe gleichzeitig in Benutzung sein können (bereit, wartend, in Wartung)."""
        return sum(f["cap"] for f in self.params["factories"] if f["opens"] is None or f["opens"] <= day)

    def _build(self, stage, until):
        while self.next_build[stage] <= until or not self.stock[stage]:
            cryo = self.next_build[stage]
            if self.skip[stage] > 0:
                self.skip[stage] -= 1  # Fahrzeug gehört zu einem der nahen Flüge
            elif len(self.stock[stage]) < self._cap(cryo) or not self.stock[stage]:
                heapq.heappush(self.stock[stage], (cryo + self._latency(stage, cryo), 0))
            # sonst ist die Obergrenze erreicht: gebaut wird nur Ersatz für verlorene oder ausgemusterte Fahrzeuge
            self.next_build[stage] += self._interval(stage, cryo)

    def block(self, day, days):
        """Ein beschädigter Startplatz steht still, die anderen fliegen weiter."""
        open_pads = [i for i, p in enumerate(self.params["pads"]) if (p["opens"] is None or p["opens"] <= day) and self.blocked.get(i, -1) < day]
        if open_pads:
            pad = self.rng.choice(open_pads)
            self.blocked[pad] = day + days
        return len(open_pads) <= 1

    def pad_gap(self, day):
        """Tage zwischen zwei Starts bei den Startplätzen, die an diesem Tag fertig und nicht gesperrt sind."""
        gap = self.base_gap * self.fc["pad_learning"] ** (max(day, 0) / 365)
        by_site = {}
        for i, pad in enumerate(self.params["pads"]):
            if (pad["opens"] is None or pad["opens"] <= day) and self.blocked.get(i, -1) < day:
                by_site[pad["site"]] = by_site.get(pad["site"], 0) + 1
        if not by_site:
            return min(self.blocked.values()) - day + gap
        return 365 / sum(min(self.fc["site_limits"][site], count * 365 / gap) for site, count in by_site.items())

    def land(self, stage, start, flown):
        """Geborgene Stufen gehen in die Wartung und stehen danach wieder bereit."""
        c = self.params["stages"][stage]
        if start >= c["start"]:
            years = (start - c["start"]) / 365
            recovery = min(.97, c["recovery"] * interpolate(self.fc["recovery_share"], years))
            if flown + 1 < c["life"] and self.rng.random() < recovery:
                service = max(c["min_turnaround"], c["first_turnaround"] * self.params["learning"] ** years)
                heapq.heappush(self.stock[stage], (start + service * self.rng.lognormvariate(0, self.fc["turnaround_sigma"]), flown + 1))

    def launch(self, earliest):
        """Startet am frühesten möglichen Tag."""
        for stage in self.stock:
            self._build(stage, earliest)
        ready = {stage: self.stock[stage][0][0] for stage in self.stock}
        start = max(earliest, *ready.values())
        reused = {}
        for stage in self.params["stages"]:
            _, flown = heapq.heappop(self.stock[stage])
            reused[stage] = flown > 0
            self.land(stage, start, flown)
        return start, reused


def stand_down(classes, rng, n, lt):
    """Pause nach einem Zwischenfall: Schwere nach Anteil losen, Tage gleichverteilt im Bereich der Klasse.

    Lange Pausen (Startplatz beschädigt) werden mit der Flugzahl seltener, wie bei Falcon 9; ihr Anteil geht an die übrigen Klassen."""
    long_share = [max(lt["long_pause_min_share"], c["share"] * (n / 14) ** lt["long_pause_exponent"]) if c.get("pad_damage") else None for c in classes]
    rest = sum(c["share"] for c, s in zip(classes, long_share) if s is None)
    free = 1 - sum(s for s in long_share if s is not None)
    shares = [s if s is not None else c["share"] / rest * free for c, s in zip(classes, long_share)]
    c = rng.choices(classes, shares)[0]
    return rng.uniform(*c["days"]), bool(c.get("pad_damage"))


def forecast_years(data, as_of, runs, last_year=2032, seed=2, numbers=None):
    """Flüge je Jahr, mit Pausen nach Zwischenfällen. Die nahen Flüge kommen unverändert aus der Prognose."""
    lt = data.cfg["long_term"]
    rng = random.Random(seed)
    current = 365 / statistics.median([g["gap"] for g in gaps(data) if g["version"] == "V3" and not g["transition"]] or [65])
    produced = max(production_rate(data, as_of), 3)
    fleet_flights = {y: {"flights": 0, "reused_ship": 0} for y in range(as_of.year, last_year + 1)}
    fleet_samples = []
    years = list(range(as_of.year, last_year + 1))
    names = list(lt["scenario_weights"])
    per_year = {y: [] for y in years}
    by_scenario = {s: {y: [] for y in years} for s in names}
    flown_before = {f["n"] for f in data.flights if d(f["date"]) <= as_of}
    done_year = {y: sum(1 for f in data.flights if d(f["date"]).year == y and d(f["date"]) <= as_of) for y in years}
    horizon = date(last_year + 4, 12, 31)
    first = max(flown_before, default=0) + 1
    numbers = numbers or list(range(first, first + len(runs[0])))
    near_vehicles = {"ship": [data.assignment(n)[1] for n in numbers], "booster": [data.assignment(n)[0] for n in numbers]}
    flight_days = []
    for run in runs:
        scenario = rng.choices(names, [lt["scenario_weights"][s] for s in names])[0]
        if scenario == "falcon":
            path = growth_path(lt["falcon_growth"] * math.exp(rng.gauss(0, lt["falcon_growth_sigma"])), lt["year_sigma"], rng)
            rate = lambda day, path=path: current * path((day - as_of).days)
        elif scenario == "fleet":
            rate = None
        else:
            rate = target_rate_fn(lt, lt["slip_multiplier"] * math.exp(rng.gauss(0, .25)), as_of)
        scale = math.exp(rng.gauss(0, .2))
        hazard_factor = math.exp(rng.gauss(0, .3))
        params = None
        if scenario == "fleet":
            params = sample_fleet(data, as_of, rng, near_vehicles)
            fleet_samples.append(params)
        count = dict(done_year)
        near = sorted(run)
        for x in near:
            day = as_of + timedelta(days=round(x))
            if day.year in count:
                count[day.year] += 1
        day = as_of + timedelta(days=round(near[-1]))
        n = len(flown_before) + len(near)
        local = random.Random(rng.random())
        days_list = [(as_of + timedelta(days=round(x))).toordinal() for x in near]
        fleet = None
        if params:
            # Die nahen Flüge fliegen wie prognostiziert; ihre Stufen können geborgen und wieder genutzt werden
            fleet = Fleet(data, params, local)
            for x in near:
                for stage in ("ship", "booster"):
                    fleet.land(stage, x, 0)
        while True:
            if fleet:
                step = fleet.pad_gap((day - as_of).days) * local.lognormvariate(0, lt["fleet"]["pad_gap_sigma"])
            else:
                r = max(rate(day) * scale, 1.0)
                step = 365 / r * local.lognormvariate(0, lt["gap_sigma"])
            # Das Falcon-Wachstum enthält die Pausen nach Zwischenfällen schon
            if scenario != "falcon":
                h = min(.5, lt["hazard_at_14"] * hazard_factor * (n / 14) ** lt["hazard_exponent"])
                if local.random() < h:
                    pause, pad_damage = stand_down(lt["stand_down"], local, n, lt)
                    pause *= (n / 14) ** -0.3
                    # Ein beschädigter Startplatz hält im Flotten-Szenario nur sich selbst auf, solange es andere gibt
                    if not (fleet and pad_damage and not fleet.block((day - as_of).days, pause)):
                        step += pause
            reused = None
            if fleet:
                start, reused = fleet.launch((day - as_of).days + max(1, round(step)))
                day = as_of + timedelta(days=round(start))
            else:
                day += timedelta(days=max(1, round(step)))
            n += 1
            if day > horizon:
                break
            days_list.append(day.toordinal())
            if day.year in count:
                count[day.year] += 1
                if fleet:
                    row = fleet_flights[day.year]
                    row["flights"] += 1
                    row["reused_ship"] += reused["ship"]
        flight_days.append(days_list)
        for y in years:
            per_year[y].append(count[y])
            by_scenario[scenario][y].append(count[y])

    def stats(values):
        s = sorted(values)
        pick = lambda p: s[min(len(s) - 1, int(p * len(s)))]
        return {"p10": pick(.1), "p25": pick(.25), "p50": pick(.5), "p75": pick(.75), "p90": pick(.9)}

    middle_day = lambda values: str(as_of + timedelta(days=round(statistics.median(values)))) if values else None
    fleet_view = {
        "reuse_share": {str(y): round(100 * r["reused_ship"] / r["flights"]) for y, r in fleet_flights.items() if r["flights"] and y > as_of.year},
        "first_ship_reuse": middle_day([p["stages"]["ship"]["start"] for p in fleet_samples]),
        "pads": [{"name": pad["name"], "opens": None if pad.get("active") else middle_day([p["pads"][i]["opens"] for p in fleet_samples])} for i, pad in enumerate(lt["fleet"]["pads"])],
        "factories": [{"name": f["name"], "cap": f["cap"], "opens": None if f.get("active") else middle_day([p["factories"][i]["opens"] for p in fleet_samples])} for i, f in enumerate(lt["fleet"]["factories"])],
    }
    out = {"flight_days": flight_days, "current_rate": round(current, 1), "production_12m": produced, "fleet": fleet_view, "scenarios": {}}
    out["per_year"] = {str(y): stats(v) for y, v in per_year.items()}
    total_before = sum(1 for f in data.flights if d(f["date"]).year < as_of.year)
    cum = [total_before] * len(runs)
    out["cumulative"] = {}
    for y in years:
        cum = [a + b for a, b in zip(cum, per_year[y])]
        out["cumulative"][str(y)] = stats(cum)
    for s, table in by_scenario.items():
        out["scenarios"][s] = {str(y): stats(v) for y, v in table.items() if v}
    return out


def backtest(data, sims=700):
    """Rechnet vergangene Flüge nur mit dem damaligen Wissen nach."""
    rows = []
    gap_all = gaps(data)
    for f in data.flights:
        if f["n"] < 7:
            continue
        launch = d(f["date"])
        for horizon in (60, 30, 14, 7):
            as_of = launch - timedelta(days=horizon)
            if as_of <= d(data.flight(f["n"] - 1)["date"]):
                continue
            past = data.flights
            data.flights = [x for x in past if d(x["date"]) <= as_of]
            try:
                fc, runs, numbers = forecast_near(data, as_of, count=1, sims=sims, seed=f["n"] * 100 + horizon)
            finally:
                data.flights = past
            samples = [r[0] for r in runs]
            s = sorted(samples)
            actual = horizon
            p10, p25, p50, p75, p90 = (s[int(p * len(s))] for p in (.1, .25, .5, .75, .9))
            net = net_as_of(data, f["n"], as_of)
            pool = [g["gap"] for g in gap_all if g["n"] < f["n"] and not g["excluded"] and not g["transition"]][-5:]
            cadence = (d(data.flight(f["n"] - 1)["date"]) + timedelta(days=statistics.median(pool)) - as_of).days if pool else None
            rows.append({"n": f["n"], "horizon": horizon, "error": round(p50 - actual, 1), "abs_error": round(abs(p50 - actual), 1),
                         "in50": p25 <= actual <= p75, "in80": p10 <= actual <= p90, "mode": fc[0]["mode"], "actual": f["date"],
                         "net_error": (d(net["net"]) - launch).days if net else None,
                         "cadence_error": cadence - actual if cadence is not None else None})
    return rows


def backtest_summary(rows):
    out = {}
    for h in (60, 30, 14, 7, "alle"):
        sel = [r for r in rows if h == "alle" or r["horizon"] == h]
        if not sel:
            continue
        nets = [abs(r["net_error"]) for r in sel if r["net_error"] is not None]
        model_for_net = [r["abs_error"] for r in sel if r["net_error"] is not None]
        cad = [abs(r["cadence_error"]) for r in sel if r["cadence_error"] is not None]
        out[str(h)] = {"count": len(sel), "model_mae": round(statistics.mean(r["abs_error"] for r in sel), 1),
                       "model_bias": round(statistics.mean(r["error"] for r in sel), 1),
                       "in50": round(sum(r["in50"] for r in sel) / len(sel), 2), "in80": round(sum(r["in80"] for r in sel) / len(sel), 2),
                       "net_mae": round(statistics.mean(nets), 1) if nets else None, "net_count": len(nets),
                       "model_mae_where_net": round(statistics.mean(model_for_net), 1) if model_for_net else None,
                       "cadence_mae": round(statistics.mean(cad), 1) if cad else None}
    return out


def history_track(data, n, start, end, step=7, sims=None, seed=None):
    """Wie hätte das Modell einen Flug im Zeitverlauf gesehen?"""
    track, as_of = [], start
    past = data.flights
    while as_of <= end:
        data.flights = [x for x in past if d(x["date"]) <= as_of]
        try:
            fc, _, _ = forecast_near(data, as_of, count=1, sims=sims, seed=seed if seed is not None else n * 10000 + as_of.toordinal() % 1000)
        finally:
            data.flights = past
        net = net_as_of(data, n, as_of)
        if fc and fc[0]["n"] == n:
            track.append({"as_of": str(as_of), "p10": fc[0]["p10"], "p50": fc[0]["p50"], "p90": fc[0]["p90"], "mode": fc[0]["mode"], "net": net["net"] if net else None})
        as_of += timedelta(days=step)
    return track


def milestone_stats():
    ms = load("milestones")
    today = date.today()
    done = []
    for m in ms["done"]:
        lead = (d(m["target"]) - d(m["announced"])).days
        actual = (d(m["actual"]) - d(m["announced"])).days
        done.append({**m, "lead": lead, "actual_lead": actual, "ratio": round(actual / lead, 2), "slip": (d(m["actual"]) - d(m["target"])).days})
    still = []
    for m in ms["open"]:
        lead = (d(m["target"]) - d(m["announced"])).days
        so_far = (today - d(m["announced"])).days
        still.append({**m, "lead": lead, "actual_lead": so_far, "ratio_min": round(so_far / lead, 2), "overdue": today > d(m["target"])})
    median = lambda seq: round(statistics.median(seq), 2) if seq else None
    groups = {
        "Lange Vorläufe (über 12 Monate)": [x["ratio"] for x in done if x["lead"] > 365],
        "Mittlere Vorläufe (3–12 Monate)": [x["ratio"] for x in done if 90 < x["lead"] <= 365],
        "Kurze Vorläufe (unter 3 Monaten)": [x["ratio"] for x in done if x["lead"] <= 90],
        "Falcon und Dragon, alle": [x["ratio"] for x in done if x["program"] != "Starship"],
        "Starship, alle": [x["ratio"] for x in done if x["program"] == "Starship"],
    }
    short_slips = [x["slip"] for x in done if x["kind"] == "kurz"]
    return {"done": done, "open": still, "groups": {k: {"median": median(v), "n": len(v)} for k, v in groups.items()},
            "short_slip_median": median(short_slips)}


def _fit(points):
    """Logarithmische Trendlinie; Rückgabe: Änderung in Prozent je Einheit von x."""
    points = [(x, y) for x, y in points if y and y > 0]
    if len(points) < 4:
        return None
    mx = statistics.mean(x for x, _ in points)
    my = statistics.mean(math.log(y) for _, y in points)
    den = sum((x - mx) ** 2 for x, _ in points)
    if not den:
        return None
    slope = sum((x - mx) * (math.log(y) - my) for x, y in points) / den
    return slope


def _rolling(values, width=3):
    out = []
    for i in range(len(values)):
        window = [v for v in values[max(0, i - width + 1): i + 1] if v is not None]
        out.append(statistics.median(window) if len(window) == width or (i >= width - 1 and window) else None)
    return out


def _median_by(rows, field):
    groups = {}
    for r in rows:
        if r.get(field) is not None:
            groups.setdefault(r["version"], []).append(r[field])
    return {k: statistics.median(v) for k, v in groups.items()}


def trends(data, steps_table):
    """Wie entwickeln sich Flugabstand, Testkampagne und Fertigungstakt?"""
    gap_rows = gaps(data)
    normal = [g for g in gap_rows if not g["excluded"] and not g["transition"]]
    slope = _fit([(g["n"], g["gap"]) for g in normal])
    rolled = _rolling([g["gap"] if not g["excluded"] and not g["transition"] else None for g in gap_rows])
    gap_series = [{**g, "rolling": rolled[i]} for i, g in enumerate(gap_rows)]
    table = durations(data)
    campaign = {}
    for kind, field in (("ship", "ship_cryo_launch"), ("booster", "booster_cryo_launch")):
        rows = []
        for r in table:
            cryo = r.get(f"{kind}_cryo")
            if cryo:
                rows.append({"name": r[kind], "n": r["n"], "version": r["version"], "days": (d(r["date"]) - d(cryo)).days})
        recent = [x for x in rows if x["version"] != "V1"]
        fit = _fit([(x["n"], x["days"]) for x in recent])
        campaign[kind] = {"rows": rows, "median": _median_by(rows, "days"), "pct_per_10": round((math.exp(10 * fit) - 1) * 100) if fit is not None else None}
    cadence = {}
    for prefix, floor in (("S", 24), ("B", 7)):
        firsts = []
        for name in data.vehicles:
            if re.fullmatch(rf"{prefix}\d+", name) and int(name[1:]) >= floor:
                c = data.cryo_first(name)
                if c:
                    firsts.append((int(name[1:]), name, c))
        firsts.sort()
        rows = []
        for a, b in zip(firsts, firsts[1:]):
            version = data.steps["versions"].get(b[1]) or ("V3" if (prefix == "S" and b[0] >= 39) or (prefix == "B" and b[0] >= 18) else "V2" if (prefix == "S" and b[0] >= 33) or (prefix == "B" and b[0] >= 14) else "V1")
            rows.append({"name": b[1], "date": str(b[2]), "version": version, "days": (b[2] - a[2]).days})
        rows = [r for r in rows if r["days"] >= 0]
        med = _median_by(rows, "days")
        last_year_count = sum(1 for _, _, c in firsts if c >= firsts[-1][2] - timedelta(days=365))
        fit = _fit([(d(r["date"]).toordinal() / 365.25, r["days"]) for r in rows if r["days"] > 0 and r["version"] != "V1"])
        cadence[prefix] = {"rows": rows, "median": med, "last_12_months": last_year_count, "growth_per_year": round(math.exp(-fit), 2) if fit is not None else None}
    pre = []
    for row in steps_table:
        cells = row["cells"]
        start, done, cryo = (cells.get(k, {}).get("date") for k in ("stack_start", "stack_done", "cryo"))
        pre.append({"name": row["vehicle"], "stacking": (d(done) - d(start)).days if start and done and d(done) >= d(start) else None,
                    "wait": (d(cryo) - d(done)).days if cryo and done and d(cryo) >= d(done) else None})
    return {"gaps": gap_series, "gap_pct_per_10": round((math.exp(10 * slope) - 1) * 100) if slope is not None else None, "gap_median": _median_by(normal, "gap"), "gap_count": len(normal),
            "campaign": campaign, "cadence": cadence, "stacking": [x for x in pre if x["stacking"] is not None or x["wait"] is not None]}
