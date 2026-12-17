#!/usr/bin/env python3
"""
FlashScore mobile text-feed ingestor and fixture scanner.

Usage:
  python flashscore_ingest.py flashscore_feed.txt
  python flashscore_ingest.py flashscore_feed.txt --date 2026-12-19

Outputs:
  output/fixtures.json
  output/fixtures.csv
  output/scan_report.json

This parser extracts fixtures; it does NOT pretend the fixture list contains
standings or performance statistics. Without verified table/stat data, fixtures
remain REVIEW rather than PASS.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Optional

TIME_RE = re.compile(r"^\s*(\d{1,2}:\d{2})\s*(.*?)\s*$")
ODDS_RE = re.compile(r"\[\s*([0-9.]+)\s*\|\s*([0-9.]+)\s*\|\s*([0-9.]+)\s*\]\s*$")
STATUS_RE = re.compile(r"^(Postponed|Cancelled|Canceled|Abandoned|Suspended|Finished|Live)\s*", re.I)

NOISE_EXACT = {
    "Advertisement", "REFRESH NOW", "Top",
    "Football | Basketball | Tennis | Ice hockey | Field hockey | Handball | Volleyball | Baseball | Am. football | Rugby Union | Cricket | More sports »",
    "Bet on Football from your mobile with 1xBet!",
    "Odds provided by 1xBet - Bet now!",
    "Bet on from your mobile with 1xBet!",
    "Gamble Responsibly. Gambling Therapy. 18+",
}
NOISE_PREFIXES = (
    "m.Flashscore.", "Copyright ©", "Discover more",
    "Live Football Scores", "Sports Live Scores", "Sports Betting Offers",
    "Football League Standings", "Serie A News", "Bundesliga Match Results",
    "Liga Alef Updates", "Stream Soccer", "Track Live Scores",
)

def clean_line(line: str) -> str:
    return re.sub(r"\s+", " ", line.replace("\xa0", " ")).strip()

def is_noise(line: str) -> bool:
    if not line:
        return True
    if line in NOISE_EXACT:
        return True
    if any(line.startswith(prefix) for prefix in NOISE_PREFIXES):
        return True
    if line.lower() in {"today | yesterday | tomorrow | more days »",
                        "all games | live | finished | odds",
                        "sports"}:
        return True
    return False

def parse_odds(text: str):
    match = ODDS_RE.search(text)
    if not match:
        return text.strip(), None
    odds = [float(match.group(i)) for i in range(1, 4)]
    return text[:match.start()].strip(), odds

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

    # FlashScore text commonly separates teams with " - ".
    if " - " not in rest:
        return None
    home, away = rest.split(" - ", 1)
    home, away = home.strip(), away.strip()
    if not home or not away:
        return None

    # Remove stray trailing separators.
    away = away.rstrip(" -").strip()
    if not away:
        return None

    return {
        "date": feed_date,
        "kickoff_local": kickoff,
        "competition": competition or "UNKNOWN",
        "home_team": home,
        "away_team": away,
        "status": status,
        "odds_1x2": odds,
        "home_position": None,
        "away_position": None,
        "home_goal_difference": None,
        "away_goal_difference": None,
        "home_goals_scored_avg": None,
        "home_goals_conceded_avg": None,
        "home_conversion_rate": None,
        "away_goals_scored_avg": None,
        "away_goals_conceded_avg": None,
        "away_conversion_rate": None,
        "decision": "REVIEW",
        "reason": "Standings and team performance statistics not present in this fixture feed."
    }

def parse_feed(raw: str, date_override: Optional[str] = None):
    fixtures = []
    competition = ""
    feed_date = date_override
    sport = "FOOTBALL"
    noise_count = 0
    unparsed_time_lines = []

    for original in raw.splitlines():
        line = clean_line(original)
        if is_noise(line):
            noise_count += 1
            continue

        # Recognize the date from FlashScore page heading.
        date_match = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", line)
        if date_match and not feed_date:
            d, m, y = map(int, date_match.groups())
            feed_date = f"{y:04d}-{m:02d}-{d:02d}"
            continue

        if line.startswith("Football »"):
            sport = "FOOTBALL"
            continue
        if line.startswith("Basketball »"):
            sport = "BASKETBALL"
            continue
        if line.startswith("Tennis »"):
            sport = "TENNIS"
            continue

        # Competition headers such as "ENGLAND: Premier League Standings".
        if re.match(r"^[A-Z0-9 &.'()/+-]+:\s+\S", line):
            competition = line
            continue

        # Ignore other page headings and non-fixture text.
        if line.startswith(("Today |", "All Games |")):
            continue

        if re.match(r"^\d{1,2}:\d{2}", line):
            item = parse_fixture_line(line, competition, feed_date)
            if item:
                item["sport"] = sport
                fixtures.append(item)
            else:
                unparsed_time_lines.append(line)

    # De-duplicate by date/time/competition/teams; keep first occurrence.
    unique = {}
    duplicate_count = 0
    for f in fixtures:
        key = (
            f["date"], f["kickoff_local"], f["competition"].casefold(),
            f["home_team"].casefold(), f["away_team"].casefold()
        )
        if key in unique:
            duplicate_count += 1
            continue
        unique[key] = f

    fixtures = list(unique.values())

    for f in fixtures:
        if f["status"] in {"POSTPONED", "CANCELLED", "ABANDONED"}:
            f["decision"] = "EXCLUDE"
            f["reason"] = f"Fixture status is {f['status']}."
        elif f["status"] in {"FINISHED", "LIVE", "SUSPENDED"}:
            f["decision"] = "EXCLUDE"
            f["reason"] = f"Not an eligible upcoming fixture: {f['status']}."
        else:
            f["decision"] = "REVIEW"
            f["reason"] = (
                "Fixture parsed, but table position, goal difference, "
                "scoring/conceding averages and conversion rates must be joined "
                "from verified league/statistics data."
            )

    return fixtures, {
        "sport_detected": sport,
        "feed_date": feed_date,
        "noise_lines_skipped": noise_count,
        "duplicate_fixtures_removed": duplicate_count,
        "unparsed_time_lines": unparsed_time_lines,
    }

def scan_with_stats(fixtures, stats_by_team):
    """
    Optional second-stage rule engine.

    stats_by_team keys must be stable team IDs or normalized names.
    Required values per team:
      position, goal_difference, goals_scored_avg,
      goals_conceded_avg, conversion_rate

    The user's weighted comparison is:
      home score = 2*scored + 1*defensive_strength + 2*conversion
      away score = 1*scored + 1*defensive_strength + 1*conversion

    For comparable weighted values, each metric is normalized to [0, 1].
    Defensive strength = 1 - normalized goals_conceded_avg.
    A PASS requires the table gate and home weighted score > away score.
    """
    def norm(value, low, high):
        if value is None or high <= low:
            return None
        return max(0.0, min(1.0, (float(value) - low) / (high - low)))

    for f in fixtures:
        if f["decision"] != "REVIEW":
            continue
        h = stats_by_team.get(f["home_team"].casefold())
        a = stats_by_team.get(f["away_team"].casefold())
        if not h or not a:
            f["reason"] = "Missing verified statistics for one or both teams."
            continue

        required = ("position", "goal_difference", "goals_scored_avg",
                    "goals_conceded_avg", "conversion_rate")
        if any(h.get(k) is None for k in required) or any(a.get(k) is None for k in required):
            f["reason"] = "Incomplete team statistics; cannot evaluate rules."
            continue

        table_gate = (
            h["position"] < a["position"]
            and h["goal_difference"] > 0
            and a["goal_difference"] < 0
        )
        if not table_gate:
            f["decision"] = "REJECT"
            f["reason"] = "Failed table gate: home must rank higher with +GD; away must have -GD."
            continue

        # Normalize using the two teams' values; if equal, use neutral 0.5.
        def pair_norm(x, y, invert=False):
            lo, hi = min(float(x), float(y)), max(float(x), float(y))
            nx = 0.5 if hi == lo else (float(x) - lo) / (hi - lo)
            ny = 0.5 if hi == lo else (float(y) - lo) / (hi - lo)
            if invert:
                nx, ny = 1 - nx, 1 - ny
            return nx, ny

        hs, aw = pair_norm(h["goals_scored_avg"], a["goals_scored_avg"])
        hd, ad = pair_norm(h["goals_conceded_avg"], a["goals_conceded_avg"], invert=True)
        hc, ac = pair_norm(h["conversion_rate"], a["conversion_rate"])

        home_score = 2 * hs + hd + 2 * hc
        away_score = aw + ad + ac

        f["home_weighted_score"] = round(home_score, 4)
        f["away_weighted_score"] = round(away_score, 4)
        f["decision"] = "PASS" if home_score > away_score else "REJECT"
        f["reason"] = (
            "Table gate passed; home weighted advantage is higher."
            if f["decision"] == "PASS"
            else "Table gate passed, but home weighted advantage is not higher."
        )
    return fixtures

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", help="Path to saved FlashScore text feed (.txt)")
    ap.add_argument("--date", help="Override feed date, YYYY-MM-DD")
    ap.add_argument("--out", default="output", help="Output directory")
    args = ap.parse_args()

    source = Path(args.input)
    if not source.exists():
        raise SystemExit(f"Input file not found: {source}")

    raw = source.read_text(encoding="utf-8-sig", errors="replace")
    fixtures, meta = parse_feed(raw, args.date)

    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)

    (outdir / "fixtures.json").write_text(
        json.dumps(fixtures, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    if fixtures:
        with (outdir / "fixtures.csv").open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(fixtures[0].keys()))
            writer.writeheader()
            writer.writerows(fixtures)

    decisions = Counter(f["decision"] for f in fixtures)
    statuses = Counter(f["status"] for f in fixtures)
    report = {
        "generated_at_utc": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "input_file": str(source),
        "feed_metadata": meta,
        "fixtures_extracted": len(fixtures),
        "decision_counts": dict(decisions),
        "status_counts": dict(statuses),
        "important_limit": (
            "No fixture can PASS from a fixture-list feed alone. "
            "Verified standings and team statistics are required."
        ),
    }
    (outdir / "scan_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(json.dumps(report, indent=2, ensure_ascii=False))
    print(f"\nSaved results to: {outdir.resolve()}")

if __name__ == "__main__":
    main()
