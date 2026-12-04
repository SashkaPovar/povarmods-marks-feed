#!/usr/bin/env python3
"""
PovarMods - Marks & Mastery: 30-day Lesta (RU) thresholds collector (Python 3, stdlib only).

Source: public JSON API v2 of https://poliroid.me (cluster "ru" = Mir Tankov / Lesta).
No API key and no secrets required.

Output (same schema the mod already reads, see thresholds_api.merge_remote_history_payload):
  docs/thresholds_30d.json
  docs/thresholds_30d.json.gz
  {"schema": 1, "days": {"YYYY-MM-DD": {"<intCD>": [d65, d85, d95, d100, x3, x2, x1, xMaster]}}}

Modes:
  python collect_lesta_thresholds.py             daily run: today's snapshot (2 bulk requests,
                                                 per-vehicle fallback only for vehicles missing in bulk)
  python collect_lesta_thresholds.py --backfill  one-time: pull the last 30 days (poliroid keeps 35)
                                                 per vehicle and merge them into the archive
"""
import argparse
import concurrent.futures
import datetime
import gzip
import json
import os
import re
import sys
import time
import urllib.request

BASE = "https://poliroid.me"
CLUSTER = "ru"
MARK_KEYS = ("65", "85", "95", "100")
MAX_HISTORY_DAYS = 30
USER_AGENT = "PovarMods-ThresholdsCollector/2.0 (+https://github.com)"
MSK_OFFSET = datetime.timezone(datetime.timedelta(hours=3))
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

URL_GM_BULK = BASE + "/gunmarks/api/v2/data/%s/vehicles/%s" % (CLUSTER, ",".join(MARK_KEYS))
URL_MA_BULK = BASE + "/mastery/api/v2/data/%s/vehicles" % CLUSTER
URL_GM_LIST = BASE + "/gunmarks/api/v2/vehicles/%s/en" % CLUSTER
URL_MA_LIST = BASE + "/mastery/api/v2/vehicles/%s/en" % CLUSTER
URL_GM_ONE = BASE + "/gunmarks/api/v2/data/%s/vehicle/{id}/%s" % (CLUSTER, ",".join(MARK_KEYS))
URL_MA_ONE = BASE + "/mastery/api/v2/data/%s/vehicle/{id}" % CLUSTER


def msk_game_day(ts=None):
    """Matches mod _today_key(): Moscow time (UTC+3), game day rolls over at 04:00 MSK."""
    dt = datetime.datetime.fromtimestamp(ts if ts is not None else time.time(), tz=MSK_OFFSET)
    if dt.hour < 4:
        dt = dt - datetime.timedelta(days=1)
    return dt.strftime("%Y-%m-%d")


def safe_int(val, default=0):
    try:
        return int(round(float(val)))
    except Exception:
        return default


def http_get(url, timeout=45):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_json(url, retries=4, timeout=45):
    """Strict fetch: returns parsed JSON 'data' payload or raises RuntimeError."""
    last = None
    for attempt in range(1, retries + 1):
        try:
            parsed = json.loads(http_get(url, timeout).decode("utf-8"))
            if parsed.get("status") != "ok":
                raise RuntimeError("API status=%r" % parsed.get("status"))
            return parsed["data"]
        except Exception as err:  # truncated/stalled bodies surface here as JSON errors
            last = err
            if attempt < retries:
                time.sleep(2 * attempt)
    raise RuntimeError("GET %s failed: %s" % (url, last))


def salvage_bulk(url, value_re, retries=3):
    """Bulk endpoints are big. If the body arrives truncated, keep every COMPLETE record we got."""
    best = {}
    for attempt in range(1, retries + 1):
        try:
            chunks = []
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    while True:
                        chunk = resp.read(8192)
                        if not chunk:
                            break
                        chunks.append(chunk)
            except Exception as err:
                # stalled/aborted body: keep every byte received before the failure
                chunks.append(getattr(err, "partial", b"") or b"")
            raw = b"".join(chunks)
            text = raw.decode("utf-8", "replace")
            found = {}
            for m in value_re.finditer(text):
                found[int(m.group(1))] = m
            if len(found) > len(best):
                best = found
            try:
                json.loads(text)  # complete body -> no need for more attempts
                break
            except Exception:
                time.sleep(2 * attempt)
        except Exception:
            time.sleep(2 * attempt)
    return best


GM_REC_RE = re.compile(r'\{"id":(\d+),"marks":\{"65":(\d+),"85":(\d+),"95":(\d+),"100":(\d+)\}\}')
MA_REC_RE = re.compile(r'\{"id":(\d+),"mastery":\[(\d+),(\d+),(\d+),(\d+)\]\}')
LIST_ID_RE = re.compile(r'\[(\d+),"[a-z0-9_\-]+","[a-z_]+"')


def bulk_marks():
    return {cd: [int(m.group(i)) for i in range(2, 6)] for cd, m in salvage_bulk(URL_GM_BULK, GM_REC_RE).items()}


def bulk_mastery():
    return {cd: [int(m.group(i)) for i in range(2, 6)] for cd, m in salvage_bulk(URL_MA_BULK, MA_REC_RE).items()}


def vehicle_ids_from_lists():
    ids = set()
    for url in (URL_GM_LIST, URL_MA_LIST):
        try:
            data = fetch_json(url, retries=2)
            for row in data["data"]["vehicles"]:
                ids.add(int(row[0]))
        except Exception:
            for m in salvage_bulk(url, LIST_ID_RE, retries=2).values():
                ids.add(int(m.group(1)))
    return ids


def fetch_vehicle_history(cd):
    """Returns {date: [d65, d85, d95, d100, x3, x2, x1, xM]} (partial rows allowed) for one vehicle."""
    out = {}
    try:
        gm = fetch_json(URL_GM_ONE.format(id=cd), retries=3)["data"]
        for row in gm:
            day = row.get("date")
            marks = row.get("marks") or {}
            if isinstance(day, str) and DATE_RE.match(day):
                out.setdefault(day, [0] * 8)[0:4] = [safe_int(marks.get(k)) for k in MARK_KEYS]
    except Exception:
        pass
    try:
        ma = fetch_json(URL_MA_ONE.format(id=cd), retries=3)["data"]
        for row in ma:
            day = row.get("date")
            mast = row.get("mastery") or []
            if isinstance(day, str) and DATE_RE.match(day) and len(mast) >= 4:
                out.setdefault(day, [0] * 8)[4:8] = [safe_int(v) for v in mast[:4]]
    except Exception:
        pass
    return cd, out


def load_archive(json_path):
    if not os.path.isfile(json_path):
        return {}
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        days = raw.get("days") if isinstance(raw, dict) and isinstance(raw.get("days"), dict) else raw
        return {k: v for k, v in days.items() if isinstance(k, str) and DATE_RE.match(k) and isinstance(v, dict)}
    except Exception as err:
        print("[WARN] cannot read existing archive %s: %s" % (json_path, err), file=sys.stderr)
        return {}


def merge_row(day_map, cd, row):
    """Fill only missing (0) cells so a partial row never wipes a good one."""
    key = str(cd)
    cur = day_map.get(key) or [0] * 8
    merged = [cur[i] if cur[i] > 0 else row[i] for i in range(8)]
    if merged[3] > 0 or merged[7] > 0:
        day_map[key] = merged


def parallel_histories(ids, workers=6):
    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for cd, hist in pool.map(fetch_vehicle_history, sorted(ids)):
            if hist:
                results[cd] = hist
    return results


def write_archive(days_map, out_dir, source_note):
    kept = sorted(days_map.keys())[-MAX_HISTORY_DAYS:]
    pruned = {k: days_map[k] for k in kept}
    archive = {
        "schema": 1,
        "source": source_note,
        "updated_at": int(time.time()),
        "latest_day": kept[-1],
        "days_count": len(kept),
        "days": pruned,
    }
    raw = json.dumps(archive, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    json_path = os.path.join(out_dir, "thresholds_30d.json")
    gz_path = os.path.join(out_dir, "thresholds_30d.json.gz")
    with open(json_path, "wb") as f:
        f.write(raw)
    with gzip.open(gz_path, "wb", compresslevel=9) as gz:
        gz.write(raw)
    return kept, len(raw), os.path.getsize(gz_path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backfill", action="store_true", help="one-time: fill the last 30 days per vehicle")
    ap.add_argument("--out", default=os.environ.get("OUT_DIR", "docs"))
    ap.add_argument("--limit", type=int, default=0, help="debug: only first N vehicles")
    ap.add_argument("--ids", default="", help="debug: comma-separated intCD list, skips bulk/list requests")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    json_path = os.path.join(args.out, "thresholds_30d.json")
    days_map = load_archive(json_path)

    if args.ids:
        gm, ma = {}, {}
        ids = set(int(x) for x in args.ids.split(",") if x.strip())
    else:
        gm = bulk_marks()
        ma = bulk_mastery()
        print("bulk: marks=%d vehicles, mastery=%d vehicles" % (len(gm), len(ma)))
        ids = set(gm) | set(ma) | vehicle_ids_from_lists()
        for day_vehicles in days_map.values():
            ids.update(int(k) for k in day_vehicles if str(k).isdigit())
    if args.limit:
        ids = set(sorted(ids)[:args.limit])
    print("known vehicles: %d" % len(ids))

    today = msk_game_day()
    if args.backfill:
        hist = parallel_histories(ids)
        for cd, per_day in hist.items():
            for day, row in per_day.items():
                merge_row(days_map.setdefault(day, {}), cd, row)
        print("backfill: %d vehicles with history" % len(hist))
    else:
        day_map = days_map.setdefault(today, {})
        for cd in ids:
            row = (gm.get(cd) or [0, 0, 0, 0]) + (ma.get(cd) or [0, 0, 0, 0])
            merge_row(day_map, cd, row)
        missing = [cd for cd in ids if str(cd) not in day_map]
        if missing:
            print("bulk gaps -> per-vehicle fallback for %d vehicles" % len(missing))
            for cd, per_day in parallel_histories(missing).items():
                row = per_day.get(today) or per_day[max(per_day)]
                merge_row(day_map, cd, row)

    days_map = {d: v for d, v in days_map.items() if v}
    if not days_map or not any(days_map.values()):
        print("ERROR: no data collected from poliroid.me", file=sys.stderr)
        return 1

    kept, raw_len, gz_len = write_archive(days_map, args.out, "poliroid.me/api/v2 (cluster %s)" % CLUSTER)
    last = days_map[kept[-1]]
    print("OK: latest=%s vehicles(latest)=%d days=%d json=%dB gz=%dB" % (kept[-1], len(last), len(kept), raw_len, gz_len))
    return 0


if __name__ == "__main__":
    sys.exit(main())
