#!/usr/bin/env python3
"""
Builds F.R.I.D.A.Y.'s offline numbering registers (resources/numbering/) from the regulators' open data:

  • Poland  — UKE, numeracja.uke.gov.pl: who holds every number block (landline incl. area, mobile, VoIP, 70x/80x
              services, M2M, special and short numbers); blocks still held by the regulator = UNASSIGNED numbers
  • Germany — Bundesnetzagentur: mobile number blocks (015x/016x/017x) and their holders

    python -I tools/build_numbering.py --download     # fetch + build (network: only the two regulators)
    python tools/build_numbering.py --from DIR        # build from CSVs already in DIR

The register says which operator was ASSIGNED a block. A ported number keeps its prefix, so the current network may
differ — F.R.I.D.A.Y. always says so. Run as a separate process: offline_guard lets it reach only the hosts below.
"""
import csv
import io
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "resources" / "numbering"
HOSTS = ("numeracja.uke.gov.pl", "www.bundesnetzagentur.de")
UKE = "https://numeracja.uke.gov.pl/pl/{}_tables/export.csv"
BNETZA_MOBILE = ("https://www.bundesnetzagentur.de/DE/Fachthemen/Telekommunikation/Nummerierung/MobileDienste/"
                 "RNB_csv.csv?__blob=publicationFile")
UA = "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"

# table → (number column, operator column, kind, extra column for the description)
UKE_TABLES = {
    "pstn": ("Zakres (number)", "Operator (nazwa)", "stacjonarny", "Strefa (nazwa)"),
    "plmn": ("Zakres (number)", "Operator (nazwa)", "komórkowy", None),
    "voip": ("Zakres (number)", "Operator (nazwa)", "VoIP – internetowy", None),
    "ndin": ("Zakres (number)", "Operator (nazwa)", "usługowy", "Nazwa typu usługi"),
    "m2m": ("Zakres (number)", "Operator (nazwa)", "M2M – urządzenia, nie ludzie", None),
    "ndsi": ("Numer", "Operator (nazwa)", "specjalny", None),
    "aus": ("Numer", "Operator (nazwa)", "skrócony usługowy", "Opis uslugi"),
}
RANGE_RE = re.compile(r"^(\d+)(?:\(([\d,\s-]+)\))?$")


def expand(spec: str) -> list:
    """UKE range notation: '121(0,1-8)' → ['1210', '1211', …, '1218']; '4500' → ['4500']."""
    m = RANGE_RE.match((spec or "").strip())
    if not m:
        return []
    base, group = m.group(1), m.group(2)
    if not group:
        return [base]
    out = []
    for part in group.replace(" ", "").split(","):
        if "-" in part:
            a, b = part.split("-", 1)
            out += [base + str(d) for d in range(int(a), int(b) + 1)]
        elif part:
            out.append(base + part)
    return out


def _title(s: str) -> str:
    return " ".join(w.capitalize() if w.isupper() else w for w in (s or "").split()).replace("Sn ", "")


def build_pl(csvs: dict) -> dict:
    ops, kinds, notes = [], [], []

    def idx(lst, v):
        if v not in lst:
            lst.append(v)
        return lst.index(v)

    prefixes, exact = {}, {}
    for table, (numcol, opcol, kind, extra) in UKE_TABLES.items():
        text = csvs.get(table)
        if not text:
            continue
        for row in csv.DictReader(io.StringIO(text), delimiter=";"):
            op = (row.get(opcol) or "").strip()
            note = (row.get(extra) or "").strip() if extra else ""
            if table in ("pstn", "aus"):
                note = _title(note)                       # area names come in capitals: KRAKÓW → Kraków
            entry = [idx(ops, op), idx(kinds, kind), idx(notes, note)]
            target = exact if table in ("aus", "ndsi") else prefixes
            for p in expand(row.get(numcol, "")):
                target[p] = entry
    return {"country": "PL", "source": "UKE numeracja.uke.gov.pl", "built": time.strftime("%Y-%m-%d"),
            "operators": ops, "kinds": kinds, "notes": notes, "prefixes": prefixes, "exact": exact}


def build_de(text: str) -> dict:
    blocks = {}
    for row in csv.reader(io.StringIO(text), delimiter=";"):
        if len(row) >= 2 and row[0].strip().isdigit():
            blocks[row[0].strip()] = row[1].strip()
    return {"country": "DE", "source": "Bundesnetzagentur (Rufnummernblöcke Mobile Dienste)",
            "built": time.strftime("%Y-%m-%d"), "mobile_blocks": blocks}


def download() -> dict:
    sys.path.insert(0, str(ROOT))
    import offline_guard
    offline_guard.install(allowed_hosts=HOSTS)            # this process reaches the two regulators and nothing else
    import httpx
    raw = {}
    with httpx.Client(headers={"User-Agent": UA}, timeout=120, follow_redirects=True) as c:
        for t in UKE_TABLES:
            raw[t] = c.get(UKE.format(t)).content.decode("cp1250", errors="replace")
        raw["de_mobile"] = c.get(BNETZA_MOBILE).content.decode("cp1252", errors="replace")
    return raw


def from_dir(d: Path) -> dict:
    raw = {t: (d / f"{t}.csv").read_bytes().decode("cp1250", errors="replace") for t in UKE_TABLES if (d / f"{t}.csv").exists()}
    if (d / "de_mobile.csv").exists():
        raw["de_mobile"] = (d / "de_mobile.csv").read_bytes().decode("cp1252", errors="replace")
    return raw


def write(raw: dict) -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    pl = build_pl(raw)
    if len(pl["prefixes"]) < 1000:
        raise SystemExit("UKE: za mało danych — nie nadpisuję istniejącego rejestru")
    (OUT / "pl.json").write_text(json.dumps(pl, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    summary = {"pl_prefixes": len(pl["prefixes"]), "pl_exact": len(pl["exact"])}
    if raw.get("de_mobile"):
        de = build_de(raw["de_mobile"])
        if de["mobile_blocks"]:
            (OUT / "de.json").write_text(json.dumps(de, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            summary["de_mobile_blocks"] = len(de["mobile_blocks"])
    (OUT / "SOURCES.txt").write_text(
        "Polska: UKE, numeracja.uke.gov.pl (Tablice Zagospodarowania Numeracji, eksport CSV).\n"
        "Niemcy: Bundesnetzagentur, Rufnummernblöcke für Mobile Dienste (RNB_csv.csv).\n"
        f"Zbudowano: {time.strftime('%Y-%m-%d')} przez tools/build_numbering.py\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    if "--download" in sys.argv:
        print(json.dumps(write(download())))
    elif "--from" in sys.argv:
        print(json.dumps(write(from_dir(Path(sys.argv[sys.argv.index("--from") + 1])))))
    else:
        print(__doc__)
