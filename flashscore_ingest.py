#!/usr/bin/env python3
"""FlashScore mobile text-feed parser for the SolveEase eligibility scanner.

This module extracts only information visibly present in the copied feed.
It never fabricates odds, league reliability, competition membership or stats.
"""
from __future__ import annotations
import argparse, csv, json, re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

TIME_RE = re.compile(r"^\s*(\d{1,2}:\d{2})\s*(.*?)\s*$")
ODDS_RE = re.compile(r"\[\s*([0-9]+(?:\.[0-9]+)?)\s*\|\s*([0-9]+(?:\.[0-9]+)?)\s*\|\s*([0-9]+(?:\.[0-9]+)?)\s*\]\s*$")
STATUS_RE = re.compile(r"^(Postponed|Cancelled|Canceled|Abandoned|Suspended|Finished|Live)\s*", re.I)
NOISE_EXACT = {
    "Advertisement", "REFRESH NOW", "Top",
    "Today | Yesterday | Tomorrow | More days »",
    "All games | Live | Finished | Odds", "Sports",
}
NOISE_PREFIXES = (
    "m.Flashscore.", "Copyright ©", "Discover more", "Live Football Scores",
    "Sports Live Scores", "Sports Betting Offers", "Football League Standings",
    "Serie A News", "Bundesliga Match Results", "Liga Alef Updates",
    "Stream Soccer", "Track Live Scores",
)

def clean_line(line: str) -> str:
    return re.sub(r"\s+", " ", line.replace("\xa0", " ")).strip()

def is_noise(line: str) -> bool:
    if not line or line in NOISE_EXACT or any(line.startswith(p) for p in NOISE_PREFIXES):
        return True
    return line.casefold() in {"today | yesterday | tomorrow | more days »", "all games | live | finished | odds", "sports"}

def parse_odds(text: str):
    m = ODDS_RE.search(text)
    if not m:
        return text.strip(), None
    vals = [float(m.group(i)) for i in range(1, 4)]
    # FlashScore 1X2 order: home win, draw, away win.
    return text[:m.start()].strip(), vals

def parse_fixture_line(line: str, competition: str, feed_date: Optional[str]):
    tm = TIME_RE.match(line)
    if not tm:
        return None
    kickoff, rest = tm.group(1), tm.group(2).strip()
    status = "SCHEDULED"
    sm = STATUS_RE.match(rest)
    if sm:
        status = sm.group(1).upper().replace("CANCELED", "CANCELLED")
        rest = rest[sm.end():].strip()
    rest, odds = parse_odds(rest)
    if " - " not in rest:
        return None
    home, away = (x.strip() for x in rest.split(" - ", 1))
    away = away.rstrip(" -").strip()
    if not home or not away:
        return None
    return {
        "date": feed_date, "kickoff_local": kickoff,
        "competition": competition or "UNKNOWN", "home_team": home, "away_team": away,
        "status": status, "odds_1x2": odds,
        "home_win_odds": odds[0] if odds else None,
        "draw_odds": odds[1] if odds else None,
        "away_win_odds": odds[2] if odds else None,
        "professional_status": None,
        "league_reliable": None, "results_consistent": None,
        "competition_assignment_verified": False,
        "home_position": None, "away_position": None,
        "home_goal_difference": None, "away_goal_difference": None,
        "home_goals_scored_avg": None, "home_goals_conceded_avg": None,
        "home_conversion_rate": None, "away_goals_scored_avg": None,
        "away_goals_conceded_avg": None, "away_conversion_rate": None,
        "decision": "REVIEW",
        "reason": "Fixture extracted. Odds and independent competition/statistics verification must be checked separately.",
    }

def parse_feed(raw: str, date_override: Optional[str] = None):
    fixtures, competition = [], ""
    feed_date, sport = date_override, "FOOTBALL"
    noise_count, unparsed_time_lines = 0, []
    for original in raw.splitlines():
        line = clean_line(original)
        if is_noise(line):
            noise_count += 1
            continue
        dm = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", line)
        if dm and not feed_date:
            d, m, y = map(int, dm.groups())
            feed_date = f"{y:04d}-{m:02d}-{d:02d}"
            continue
        if line.startswith("Football »"):
            sport = "FOOTBALL"; continue
        if line.startswith("Basketball »"):
            sport = "BASKETBALL"; continue
        if line.startswith("Tennis »"):
            sport = "TENNIS"; continue
        if re.match(r"^[A-Z0-9 &.'()/+:-]+:\s+\S", line):
            competition = line
            continue
        if line.startswith(("Today |", "All Games |")):
            continue
        if re.match(r"^\d{1,2}:\d{2}", line):
            item = parse_fixture_line(line, competition, feed_date)
            if item:
                item["sport"] = sport
                fixtures.append(item)
            else:
                unparsed_time_lines.append(line)
    unique, duplicate_count = {}, 0
    for f in fixtures:
        key = (f["date"], f["kickoff_local"], f["competition"].casefold(), f["home_team"].casefold(), f["away_team"].casefold())
        if key in unique:
            duplicate_count += 1
        else:
            unique[key] = f
    fixtures = list(unique.values())
    for f in fixtures:
        if f["status"] in {"POSTPONED", "CANCELLED", "ABANDONED"}:
            f["decision"], f["reason"] = "EXCLUDE", f"Fixture status is {f['status']}."
        elif f["status"] in {"FINISHED", "LIVE", "SUSPENDED"}:
            f["decision"], f["reason"] = "EXCLUDE", f"Not an eligible upcoming fixture: {f['status']}."
        elif f["sport"] != "FOOTBALL":
            f["decision"], f["reason"] = "EXCLUDE", f"Unsupported sport: {f['sport']}."
    return fixtures, {
        "sport_detected": sport, "feed_date": feed_date,
        "noise_lines_skipped": noise_count,
        "duplicate_fixtures_removed": duplicate_count,
        "unparsed_time_lines": unparsed_time_lines,
        "odds_format_detected": "FlashScore bracketed 1X2 [home|draw|away]" if any(x.get("odds_1x2") for x in fixtures) else "No bracketed 1X2 odds detected",
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", help="Path to saved FlashScore text feed (.txt)")
    ap.add_argument("--date", help="Override feed date, YYYY-MM-DD")
    ap.add_argument("--out", default="output")
    args = ap.parse_args()
    source = Path(args.input)
    if not source.exists():
        raise SystemExit(f"Input file not found: {source}")
    raw = source.read_text(encoding="utf-8-sig", errors="replace")
    fixtures, meta = parse_feed(raw, args.date)
    outdir = Path(args.out); outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "fixtures.json").write_text(json.dumps(fixtures, indent=2, ensure_ascii=False), encoding="utf-8")
    if fixtures:
        with (outdir / "fixtures.csv").open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(fixtures[0].keys())); writer.writeheader(); writer.writerows(fixtures)
    counts = Counter(f["decision"] for f in fixtures)
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(), "input_file": str(source),
        "feed_metadata": meta, "fixtures_extracted": len(fixtures),
        "decision_counts": dict(counts),
        "important_limit": "A fixture feed alone cannot verify competition membership, professional status, league reliability or predictive statistics. Missing evidence must remain REVIEW.",
    }
    (outdir / "scan_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print(f"\nSaved results to: {outdir.resolve()}")

if __name__ == "__main__":
    main()
