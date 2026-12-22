"""Holt die öffentlichen Quellen. Jeder Abruf ist anonym und darf einzeln scheitern."""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "cache"
UA = "starship-prognose/1.0 (private, low-rate)"
EVENT_RE = re.compile(
    r'\{"id":(\d+),"name":"([^"]*)","notes":"((?:[^"\\]|\\.)*)","date":"([^"]*)","location":"([^"]*)",'
    r'"vid_url":"([^"]*)","info_url":"([^"]*)","status":(\d+),"starship_vehicle":(\d+),"thisType":"([^"]*)"'
)


def http_get(url, retries=3):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                return resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as err:
            if err.code != 429 or attempt == retries - 1:
                raise
            time.sleep(int(err.headers.get("Retry-After") or 20) + 3)
    raise RuntimeError("unreachable")


def parse_vehicle(html):
    """Liest Name und Testereignisse aus dem eingebetteten Datenblock einer Fahrzeugseite."""
    title = re.search(r"<title>(.*?)</title>", html, re.S)
    name = title.group(1).split("|")[0].strip() if title else ""
    body = html.replace('\\"', '"').replace("\\\\", "\\")
    events = []
    for e in EVENT_RE.findall(body):
        events.append({"name": e[1], "date": e[3], "location": e[4], "url": e[6], "status": int(e[7])})
    return {"name": name, "events": sorted(events, key=lambda x: x["date"])}


def fetch_vehicles(force_all=False):
    """Aktualisiert die Fahrzeugdaten; ältere, abgeschlossene Fahrzeuge nur bei force_all."""
    path = CACHE / "vehicles.json"
    known = json.loads(path.read_text()) if path.exists() else {}
    html = http_get("https://nextspaceflight.com/starship/")
    ids = sorted({int(x) for x in re.findall(r"/starship/hardware/(\d+)", html)})
    if not ids:
        raise ValueError("Keine Fahrzeuglinks gefunden: Seitenformat geändert?")
    newest = max(ids)
    todo = [i for i in range(1, newest + 4) if force_all or str(i) not in known or i >= newest - 12]
    changed = 0
    for i in todo:
        page = http_get(f"https://nextspaceflight.com/starship/hardware/{i}/")
        parsed = parse_vehicle(page)
        if parsed["name"] and parsed["name"] != "Next Spaceflight":
            if known.get(str(i)) != parsed:
                changed += 1
            known[str(i)] = parsed
        time.sleep(1.2)
    if not any(v["events"] for v in known.values()):
        raise ValueError("Keine Testereignisse gefunden: Seitenformat geändert?")
    path.write_text(json.dumps(known, indent=0, ensure_ascii=False))
    return {"vehicles": len(known), "updated": changed}


# Status-IDs der Launch Library vor dem Start: Go, TBD, Hold, TBC. Alle anderen heißen, dass die Rakete abgehoben hat.
# Bekannt sind 3 Success, 4 Failure, 6 In Flight, 7 Partial Failure und 9 Payload Deployed (Nutzlast ausgesetzt, Landung offen).
# Flug 16 stand am 21.12.2026 nach dem Start nur auf 9, das Programm kannte damals nur 3, 4, 6 und 7 und hielt ihn für geplant.
# Ein unbekannter Status gilt deshalb als „in_flight“, sobald die Startzeit vorbei ist.
LL2_PLANNED = {1, 2, 5, 8}
LL2_LAUNCHED = {3: "success", 4: "failure", 6: "in_flight", 7: "partial", 9: "in_flight"}


def ll2_result(status_id, net_time, now=None):
    """Ergebnis eines LL2-Eintrags oder None, solange er noch geplant ist."""
    if status_id is None or status_id in LL2_PLANNED:
        return None
    if status_id in LL2_LAUNCHED:
        return LL2_LAUNCHED[status_id]
    now = now or datetime.now(timezone.utc)
    try:
        started = datetime.fromisoformat((net_time or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return "in_flight" if started <= now else None


def fetch_ll2(since):
    """Starship-Starts ab dem letzten bekannten Flug: geflogene (Status) und geplante (NET) in einem Abruf."""
    params = {"search": "starship", "net__gte": since, "ordering": "net", "limit": 15, "mode": "normal"}
    data = json.loads(http_get("https://ll.thespacedevs.com/2.3.0/launches/?" + urllib.parse.urlencode(params)))
    if "results" not in data:
        raise ValueError(f"Launch Library: keine Ergebnisliste ({data.get('detail', 'Format geändert?')})")
    rows = []
    for item in data["results"]:
        m = re.search(r"Flight\s+(\d+)", item.get("name", ""))
        precision = (item.get("net_precision") or {}).get("abbrev", "")
        status = item.get("status") or {}
        rows.append({"name": item.get("name"), "flight": int(m.group(1)) if m else None, "net": (item.get("net") or "")[:10],
                     "net_time": item.get("net"), "precision": precision, "status": status.get("abbrev"),
                     "launched": ll2_result(status.get("id"), item.get("net")), "updated": item.get("last_updated")})
    (CACHE / "ll2.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    return rows


MISSION_LINK_RE = re.compile(r"\|\s*(previous|next)_mission\s*=\s*\[\[([^\]|#]+)(?:\|([^\]]*))?\]\]")


def _wiki_pages(titles_):
    """Abschnitt 0 der Seiten zu den Titeln; Ergebnis: angefragter Titel -> (Seitentitel, Zeitstempel, Text)."""
    params = {"action": "query", "format": "json", "prop": "revisions", "titles": "|".join(titles_),
              "rvprop": "timestamp|content", "rvslots": "main", "rvsection": 0, "redirects": 1}
    data = json.loads(http_get("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params)))["query"]
    alias = {}
    for key in ("normalized", "redirects"):
        for r in data.get(key, []):
            alias[r["from"]] = r["to"]
    pages = {}
    for page in data["pages"].values():
        for rev in page.get("revisions", []):
            pages[page["title"]] = (page["title"], rev["timestamp"], rev["slots"]["main"].get("*", ""))
    out = {}
    for t in titles_:
        target = t
        for _ in range(3):
            target = alias.get(target, target)
        if target in pages:
            out[t] = pages[target]
    return out


def fetch_wiki_net(flights):
    """Aktuelles Zieldatum aus den Wikipedia-Flugseiten der nächsten Flüge.

    Seiten werden über beide bekannten Namensschemata gesucht und zusätzlich über die Links
    "Vorheriger/Nächster Flug" der Infoboxen, damit eine erneute Umbenennung nichts verliert."""
    from datetime import date
    from wiki_net import launch_field, parse_date, titles
    flights = list(flights)
    numbers = [flights[0] - 1] + flights
    found = _wiki_pages([t for n in numbers for t in titles(n)])
    page_of = {}
    for n in numbers:
        hits = [found[t] for t in titles(n) if t in found]
        if hits:
            page_of[n] = hits[0]
    # Fehlende Seiten über die Infobox-Links der Nachbarflüge finden, Schritt für Schritt die Kette entlang
    for _ in range(len(flights)):
        linked = {}
        for title, _, text in list(page_of.values()):
            for kind, target, label in MISSION_LINK_RE.findall(text):
                m = re.search(r"(\d+)\s*$", (label or target).strip()) or re.search(r"(\d+)\s*$", target.strip())
                if m and int(m.group(1)) in flights and int(m.group(1)) not in page_of:
                    linked[int(m.group(1))] = target.strip()
        extra = _wiki_pages(sorted(set(linked.values()))) if linked else {}
        new = {n: extra[t] for n, t in linked.items() if t in extra}
        if not new:
            break
        page_of.update(new)
    rows = []
    for n in flights:
        if n not in page_of:
            continue
        title, ts, text = page_of[n]
        parsed = parse_date(launch_field(text), date.fromisoformat(ts[:10]))
        if parsed:
            rows.append({"flight": n, "net": parsed[0], "precision": parsed[1], "edited": ts[:10], "page": title})
    return rows


SECTION_RE = re.compile(r"^==\s*(?:Future|Upcoming|Planned|Scheduled)\b[^=\n]*==\s*$", re.M | re.I)
CELL_ATTR_RE = re.compile(r"""^[|!]\s*((?:[\w-]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s|]+)\s*)+)\|(?!\|)(.*)$""", re.S)
FLIGHT_LINK_RE = re.compile(r"\[\[\s*Starship flight(?: test)?\s+(\d+)\s*[|\]]", re.I)
FLIGHT_TEXT_RE = re.compile(r"\bFlight\s+(\d+)\b")


def _cells(chunk):
    """Zellen einer Tabellenzeile im Wikitext, ohne Attribute wie rowspan."""
    cells = []
    for line in re.split(r"\n(?=[|!])", chunk.strip()):
        if not line or line[0] not in "|!" or line.startswith(("{|", "|}", "|-", "|+")):
            continue
        # Mehrere Zellen in einer Zeile: "| a || b"
        for part in re.split(r"\|\||!!", line):
            part = part if part[:1] in "|!" else "|" + part
            m = CELL_ATTR_RE.match(part)
            cells.append({"attrs": m.group(1) if m else "", "text": (m.group(2) if m else part[1:]).strip()})
    return cells


def parse_wiki_list(text, ref, min_flight=1):
    """Liest geplante Flüge und Zieldaten aus dem Abschnitt "Future launches" der Startliste.

    Eine Zeile mit Datum und die folgende Beschreibungszeile (colspan) bilden einen Eintrag.
    Die Flugnummer kommt aus einem Link auf die Flugseite, sonst aus "Flight N" im Text.
    Einträge ohne Flugnummer (z. B. HLS-Missionen) und ungenaue Angaben wie "Q1 2027" fallen weg."""
    from wiki_net import parse_date
    head = SECTION_RE.search(text)
    if not head:
        raise ValueError("Abschnitt mit künftigen Starts nicht gefunden: Seitenformat geändert?")
    nxt = re.search(r"^==[^=].*==\s*$", text[head.end():], re.M)
    section = text[head.end(): head.end() + nxt.start() if nxt else len(text)]
    section = re.sub(r"<!--.*?-->", " ", section, flags=re.S)
    entries, current = [], None
    # Zeilenwechsel, Tabellenanfang und -ende trennen; sonst hängt der Kopf der nächsten Tabelle an der letzten Zeile
    for chunk in re.split(r"^\s*(?:\|-|\|\}|\{\|)[^\n]*$", section, flags=re.M):
        cells = _cells(chunk)
        if not cells or any("scope" in c["attrs"] for c in cells):
            continue
        if len(cells) == 1 and "colspan" in cells[0]["attrs"]:
            if current is not None:
                current["text"] += "\n" + cells[0]["text"]
            continue
        date = None
        number = None
        for c in cells[:3]:
            plain = re.sub(r"<ref.*?(</ref>|/>)", "", c["text"], flags=re.S).strip()
            if re.fullmatch(r"\d{1,3}", plain):
                number = int(plain)
                continue
            date = parse_date(c["text"], ref)
            break
        current = {"date": date, "number": number, "text": chunk}
        entries.append(current)
    rows, seen = [], set()
    for e in entries:
        n = e["number"]
        if n is None:
            m = FLIGHT_LINK_RE.search(e["text"]) or FLIGHT_TEXT_RE.search(re.sub(r"<ref.*?(</ref>|/>)", "", e["text"], flags=re.S))
            n = int(m.group(1)) if m else None
        if n is None or n < min_flight or n in seen or not e["date"]:
            continue
        seen.add(n)
        rows.append({"flight": n, "net": e["date"][0], "precision": e["date"][1]})
    return rows


def fetch_wiki_list(min_flight):
    """Zieldaten aus der Wikipedia-Startliste; dort steht ein Termin oft vor der eigenen Flugseite."""
    from datetime import date
    params = {"action": "query", "format": "json", "prop": "revisions", "titles": "List of Starship launches",
              "rvprop": "timestamp|content", "rvslots": "main", "redirects": 1}
    data = json.loads(http_get("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params)))
    revs = [rev for page in data["query"]["pages"].values() for rev in page.get("revisions", [])]
    if not revs:
        raise ValueError("Startliste nicht gefunden: Seite umbenannt?")
    rev = revs[0]
    rows = parse_wiki_list(rev["slots"]["main"].get("*", ""), date.fromisoformat(rev["timestamp"][:10]), min_flight)
    return [{**r, "edited": rev["timestamp"][:10]} for r in rows]


WIKIDATA_API = "https://www.wikidata.org/w/api.php"
FLIGHT_LABEL_RE = re.compile(r"^Starship Flight(?: Test)?\s+(\d+)$", re.I)


def _wd_entities(ids):
    params = {"action": "wbgetentities", "format": "json", "ids": "|".join(ids), "props": "labels|claims", "languages": "en"}
    return json.loads(http_get(WIKIDATA_API + "?" + urllib.parse.urlencode(params))).get("entities", {})


def _wd_flight_number(entity):
    m = FLIGHT_LABEL_RE.match(((entity.get("labels") or {}).get("en") or {}).get("value", "").strip())
    return int(m.group(1)) if m else None


def _wd_start_item(n):
    """Wikidata-Eintrag eines Flugs: über die Wikipedia-Seite, sonst über die Wikidata-Suche."""
    from wiki_net import titles
    params = {"action": "query", "format": "json", "prop": "pageprops", "ppprop": "wikibase_item", "titles": "|".join(titles(n)), "redirects": 1}
    pages = json.loads(http_get("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params)))["query"]["pages"]
    for page in pages.values():
        q = (page.get("pageprops") or {}).get("wikibase_item")
        if q:
            return q
    params = {"action": "wbsearchentities", "format": "json", "language": "en", "type": "item", "limit": 10, "search": f"Starship Flight {n}"}
    for hit in json.loads(http_get(WIKIDATA_API + "?" + urllib.parse.urlencode(params))).get("search", []):
        m = FLIGHT_LABEL_RE.match(hit.get("label", "").strip())
        if m and int(m.group(1)) == n:
            return hit["id"]
    return None


def _wd_time(value):
    """Wikidata-Zeitwert -> (ISO-Datum, Genauigkeit); 11 = Tag, 10 = Monat, gröber wird verworfen."""
    m = re.match(r"\+(\d{4})-(\d{2})-(\d{2})", (value or {}).get("time", ""))
    if not m:
        return None
    if value.get("precision") == 11 and m.group(3) != "00":
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}", "day"
    if value.get("precision") == 10 and m.group(2) != "00":
        return f"{m.group(1)}-{m.group(2)}-28", "month"
    return None


def _wd_launch(entity):
    """Startdatum (P619) oder, solange es unbekannt ist, dessen frühestes Datum (Qualifikator P1319)."""
    claims = (entity.get("claims") or {}).get("P619", [])
    claims = [c for c in claims if c.get("rank") != "deprecated"]
    claims.sort(key=lambda c: c.get("rank") != "preferred")
    for c in claims:
        snak = c.get("mainsnak") or {}
        if snak.get("snaktype") == "value":
            t = _wd_time((snak.get("datavalue") or {}).get("value"))
            if t:
                return t
        for q in (c.get("qualifiers") or {}).get("P1319", []):
            t = _wd_time((q.get("datavalue") or {}).get("value"))
            if t:
                return t
    return None


def fetch_wikidata_net(next_n, count=3):
    """Zieldaten aus Wikidata: vom letzten geflogenen Flug über "followed by" (P156) zu den nächsten.

    Die Flugnummer kommt aus der Bezeichnung des Eintrags; fehlt der Startpunkt, wird ab dem nächsten Flug gesucht."""
    q = _wd_start_item(next_n - 1) or _wd_start_item(next_n)
    if not q:
        raise ValueError(f"Kein Wikidata-Eintrag für Flug {next_n - 1} oder {next_n} gefunden")
    rows, visited = [], set()
    while q and q not in visited and len(visited) < count + 2:
        visited.add(q)
        entity = _wd_entities([q]).get(q) or {}
        n = _wd_flight_number(entity)
        if n is not None and n >= next_n + count:
            break
        if n is not None and n >= next_n:
            launch = _wd_launch(entity)
            if launch:
                rows.append({"flight": n, "net": launch[0], "precision": launch[1], "item": q})
        nxt = [((c.get("mainsnak") or {}).get("datavalue") or {}).get("value", {}).get("id") for c in (entity.get("claims") or {}).get("P156", [])]
        q = next((x for x in nxt if x), None)
        time.sleep(1)
    return rows
