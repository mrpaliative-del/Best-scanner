from __future__ import annotations

import hmac
import os
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from flashscore_ingest import parse_feed

app = FastAPI(
    title="SolveEase FlashScore Feed Scanner",
    version="1.3.0",
    description=(
        "Semi-automatic FlashScore scanner. Pre-prediction eligibility uses competition checks "
        "and Home Win odds only; prediction markets are reserved for the predictive engine."
    ),
)

SCAN_TOKEN = os.getenv("SCAN_TOKEN", "").strip()
MAX_FEED_BYTES = int(os.getenv("MAX_FEED_BYTES", "500000"))
MIN_ODDS = 1.25

# Explicitly recognised senior professional competitions. Add exact/partial
# competition labels through VERIFIED_PRO_COMPETITIONS when deploying.
_DEFAULT_PRO_COMPETITIONS = (
    "premier league", "championship", "league one", "league two",
    "serie a", "serie b", "bundesliga", "2. bundesliga", "la liga",
    "segunda division", "ligue 1", "ligue 2", "eredivisie",
    "primeira liga", " primeira liga", "scottish premiership",
    "belgian pro league", "jupiler pro league", "super lig",
    "mls", "major league soccer", "uefa champions league",
    "uefa europa league", "uefa conference league",
)
TRUSTED_COMPETITIONS = tuple(
    x.strip().casefold() for x in os.getenv(
        "VERIFIED_PRO_COMPETITIONS", ";".join(_DEFAULT_PRO_COMPETITIONS)
    ).split(";") if x.strip()
)



def _home_win_odds_for(fixture: dict[str, Any]) -> Any:
    """Return the explicit Home Win (1) price from a FlashScore 1X2 triplet.

    The parser stores 1X2 as [home, draw, away]. Do not derive or substitute
    1X, 12, or Over 1.5 prices here; those belong to the predictive-engine stage.
    """
    explicit = fixture.get("home_win_odds")
    if explicit not in (None, ""):
        return explicit
    odds = fixture.get("odds_1x2")
    if isinstance(odds, (list, tuple)) and len(odds) >= 1:
        return odds[0]
    if isinstance(odds, dict):
        for key in ("home", "1", "home_win"):
            if key in odds:
                return odds[key]
    return None


def _normalise_label(value: Any) -> str:
    import re
    return re.sub(r"\s+", " ", str(value or "").casefold()).strip()


def _league_exclusion_reason(competition: str, fixture: dict[str, Any]) -> str | None:
    """Return a hard exclusion only when disallowed evidence is explicit."""
    import re

    comp = _normalise_label(competition)
    home = _normalise_label(fixture.get("home_team"))
    away = _normalise_label(fixture.get("away_team"))
    combined = " ".join((comp, home, away))

    if any(term in combined for term in ("women", "woman", "ladies", "female", "lionesses", "wsl")) or re.search(r"\s+w$", home) or re.search(r"\s+w$", away):
        return "EXCLUDED_WOMENS_FIXTURE"
    if re.search(r"\b(u\s?\d{2}|under\s?\d{2}|youth|junior|academy|reserve|jong)\b", combined):
        return "EXCLUDED_YOUTH_OR_RESERVE_FIXTURE"
    if re.search(r"\b(amateur|recreational|non[- ]professional|non[- ]league amateur)\b", comp):
        return "EXCLUDED_AMATEUR_COMPETITION"
    if _normalise_label(fixture.get("professional_status")) in ("amateur", "non_professional", "non-professional"):
        return "EXCLUDED_AMATEUR_COMPETITION"
    if fixture.get("league_reliable") is False or fixture.get("results_consistent") is False:
        return "EXCLUDED_UNRELIABLE_OR_INCONSISTENT_COMPETITION"
    return None


def _competition_is_verified_professional(competition: str, fixture: dict[str, Any]) -> bool:
    status = _normalise_label(fixture.get("professional_status"))
    if status in ("professional", "pro"):
        return True
    comp = _normalise_label(competition)
    return any(label in comp for label in TRUSTED_COMPETITIONS)


def apply_pre_prediction_eligibility(fixtures: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Apply pre-prediction eligibility; this is not a prediction model."""
    for fixture in fixtures:
        fixture["prediction_status"] = "NOT_RUN"
        fixture["eligibility"] = "REVIEW"
        if fixture.get("decision") == "EXCLUDE":
            fixture["eligibility"] = "EXCLUDED"
            fixture["prediction_status"] = "NOT_RUN"
            fixture.setdefault("reason", "Fixture was excluded by the feed parser.")
            continue

        competition = str(fixture.get("competition") or "UNKNOWN").strip()
        reason = _league_exclusion_reason(competition, fixture)
        if reason:
            fixture.update(decision="EXCLUDED", eligibility="EXCLUDED", reason=reason)
            continue

        raw_price = _home_win_odds_for(fixture)
        fixture["home_win_odds"] = raw_price
        try:
            home_price = float(raw_price)
            odds_valid = 1.0 < home_price < 1000
        except (TypeError, ValueError):
            home_price, odds_valid = None, False

        if not odds_valid:
            fixture.update(decision="EXCLUDED", eligibility="EXCLUDED",
                           reason="Home Win odds are missing or invalid.")
            continue
        if home_price < MIN_ODDS:
            fixture.update(decision="EXCLUDED", eligibility="EXCLUDED",
                           reason=f"Home Win odds {home_price:.2f} are below {MIN_ODDS:.2f}.")
            continue

        if not _competition_is_verified_professional(competition, fixture):
            fixture.update(decision="REVIEW", eligibility="REVIEW",
                           reason="Home Win odds qualify, but this competition is not confirmed as a senior professional league. Add its verified competition label to VERIFIED_PRO_COMPETITIONS if confirmed.")
            continue
        if fixture.get("league_reliable") is False or fixture.get("results_consistent") is False:
            fixture.update(decision="EXCLUDED", eligibility="EXCLUDED",
                           reason="Competition reliability or result consistency is explicitly flagged as unreliable.")
            continue

        fixture.update(
            decision="ELIGIBLE",
            eligibility="PASS",
            prediction_status="PENDING",
            reason="Pre-prediction checks passed. Awaiting verified team statistics and predictive-engine evaluation.",
        )
    return fixtures


PAGE = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SolveEase · FlashScore Scanner</title>
<style>
:root{color-scheme:light}*{box-sizing:border-box}body{font:15px system-ui,sans-serif;max-width:900px;margin:20px auto;padding:0 12px;background:#f5f7fa;color:#17202a}main{background:#fff;padding:18px;border:1px solid #dce1e7;border-radius:14px}h1{font-size:1.45rem;margin:0 0 8px}h2{font-size:1.1rem;margin:22px 0 10px}textarea,input{width:100%;padding:12px;margin:7px 0 14px;border:1px solid #b9c2cc;border-radius:8px;font:inherit}textarea{min-height:190px;resize:vertical}button{padding:10px 14px;border:0;border-radius:8px;background:#17202a;color:#fff;font-weight:600;margin:3px 5px 3px 0}button:disabled{opacity:.45}.secondary{background:#e8edf2;color:#17202a}.warn{background:#fff5d8;padding:11px;border-radius:8px;margin:14px 0}.muted{color:#596575;font-size:.88rem}.summary{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:14px 0}.stat{background:#f1f4f7;border-radius:9px;padding:12px}.stat strong{display:block;font-size:1.55rem;line-height:1.2}.stat span{font-size:.78rem;color:#536171}.table-wrap{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:.88rem}th,td{text-align:left;padding:9px 7px;border-bottom:1px solid #e5e9ee;vertical-align:top}th{color:#526071;font-weight:600}.pill{display:inline-block;padding:3px 8px;border-radius:20px;background:#edf0f3;font-size:.76rem;font-weight:700}.pill.review{background:#fff1c7}.pill.exclude,.pill.excluded,.pill.reject{background:#fbe2e2}.toolbar{display:flex;gap:6px;flex-wrap:wrap;margin:10px 0}.toolbar button.active{outline:2px solid #65758a}details{margin-top:4px}summary{cursor:pointer;color:#465568;font-size:.8rem}#empty{padding:18px;text-align:center;color:#667085;background:#f7f8fa;border-radius:8px}.error{color:#a12626;white-space:pre-wrap}.fixture-name{min-width:190px}
@media(max-width:560px){.summary{grid-template-columns:repeat(2,minmax(0,1fr))}main{padding:14px}body{margin:10px auto}th,td{padding:8px 5px}}
</style></head><body><main>
<h1>SolveEase · FlashScore Scanner</h1>
<p>Paste copied FlashScore fixture text below. The scanner extracts fixtures and reports which records need verified statistics.</p>
<div class="warn"><b>Eligibility first:</b> The only odds requirement at this stage is Home Win (1) odds of at least 1.25. The scanner reads the first value in the FlashScore 1X2 odds triplet. 1X, 12 and Over 1.5 are deliberately not checked until the predictive-engine stage. Women’s, youth/junior and amateur competitions are excluded. Unrecognised competition status stays REVIEW; explicitly unreliable competitions are excluded.</div><p class="muted">After eligibility, verified form, goals, standings, goal-difference and shot statistics are still needed. Fixture-only data cannot produce a prediction PASS.</p>
<label for="token">Scan token (only if configured by the administrator)</label><input id="token" type="password" autocomplete="off" placeholder="Enter SCAN_TOKEN">
<label for="feed">FlashScore text feed</label><textarea id="feed" placeholder="Paste the copied FlashScore text here..."></textarea>
<label for="date">Optional fixture date override</label><input id="date" type="date">
<button id="run">Scan feed</button> <button id="download" class="secondary" disabled>Download full JSON</button>
<section id="output" hidden>
<h2>Scan summary</h2><div class="summary" id="summary"></div>
<p class="muted" id="meta"></p>
<h2>Fixtures</h2>
<div class="toolbar" id="filters">
<button class="secondary active" data-filter="ELIGIBLE">Eligible only</button><button class="secondary" data-filter="REVIEW">Review</button><button class="secondary" data-filter="EXCLUDED">Excluded</button><button class="secondary" data-filter="ALL">All records</button>
</div>
<div class="table-wrap"><table><thead><tr><th>Fixture</th><th>Competition</th><th>Kickoff</th><th>Home Win</th><th>Eligibility</th></tr></thead><tbody id="rows"></tbody></table></div>
<div class="toolbar"><button id="more" class="secondary" hidden>Show more</button><span id="shown" class="muted"></span></div>
</section>
<div id="empty">Waiting for a feed.</div><p id="error" class="error"></p>
<script>
let lastResult=null, activeFilter='ELIGIBLE', showAll=false;
const $=id=>document.getElementById(id);
function esc(value){return String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function render(){
 if(!lastResult)return;
 const fixtures=Array.isArray(lastResult.fixtures)?lastResult.fixtures:[];
 const counts=lastResult.decision_counts||{};
 const ec=lastResult.eligibility_counts||{};
 const stats=[['Scanned',lastResult.fixtures_extracted??fixtures.length],['Eligible',ec.PASS||0],['Review',ec.REVIEW||0],['Excluded',ec.EXCLUDED||0]];
 $('summary').innerHTML=stats.map(([label,value])=>`<div class="stat"><strong>${esc(value)}</strong><span>${esc(label)}</span></div>`).join('');
 const md=lastResult.feed_metadata||{};
 $('meta').textContent=`Date: ${md.feed_date||'not detected'} · Duplicates removed: ${md.duplicate_fixtures_removed||0} · Unparsed time lines: ${(md.unparsed_time_lines||[]).length}`;
 const filtered=fixtures.filter(f=>activeFilter==='ALL'||(activeFilter==='ELIGIBLE'?f.eligibility==='PASS':activeFilter==='EXCLUDED'?f.eligibility==='EXCLUDED':f.eligibility===activeFilter));
 const visible=showAll?filtered:filtered.slice(0,10);
 $('rows').innerHTML=visible.map((f,i)=>`<tr><td class="fixture-name"><b>${esc(f.home_team)} vs ${esc(f.away_team)}</b><details><summary>Why ${esc(f.decision||'REVIEW')}?</summary><div class="muted">${esc(f.reason||'No reason supplied.')}</div></details></td><td>${esc(f.competition)}</td><td>${esc(f.kickoff_local)}</td><td>${f.home_win_odds==null?'—':esc(Number(f.home_win_odds).toFixed(2))}</td><td><span class="pill ${String(f.eligibility||'REVIEW').toLowerCase()}">${esc(f.eligibility||'REVIEW')}</span></td></tr>`).join('');
 $('more').hidden=filtered.length<=10||showAll;
 $('shown').textContent=filtered.length?`Showing ${visible.length} of ${filtered.length} matching fixtures.`:'No fixtures match this filter.';
 if(!visible.length)$('rows').innerHTML='<tr><td colspan="5"><div id="empty">No matching fixtures.</div></td></tr>';
 $('output').hidden=false;$('empty').hidden=true;
}
$('run').addEventListener('click',async()=>{
 const feed=$('feed').value;if(!feed.trim()){$('error').textContent='Paste a feed first.';return;}
 $('error').textContent='';$('empty').hidden=false;$('empty').textContent='Scanning…';$('output').hidden=true;$('run').disabled=true;
 try{const headers={'Content-Type':'text/plain; charset=utf-8'};const token=$('token').value;if(token)headers['X-Scan-Token']=token;const date=$('date').value;const response=await fetch(date?('/scan?date='+encodeURIComponent(date)):'/scan',{method:'POST',headers,body:feed});const data=await response.json();if(!response.ok)throw new Error(data.detail||'Request failed');lastResult=data;activeFilter='ELIGIBLE';showAll=false;document.querySelectorAll('#filters button').forEach(b=>b.classList.toggle('active',b.dataset.filter==='ELIGIBLE'));$('download').disabled=false;render();}
 catch(e){$('empty').hidden=false;$('empty').textContent='Scan could not be completed.';$('error').textContent='Scan failed: '+e.message;}
 finally{$('run').disabled=false;}
});
$('filters').addEventListener('click',e=>{const b=e.target.closest('button[data-filter]');if(!b)return;activeFilter=b.dataset.filter;showAll=false;document.querySelectorAll('#filters button').forEach(x=>x.classList.toggle('active',x===b));render();});
$('more').addEventListener('click',()=>{showAll=true;render();});
$('download').addEventListener('click',()=>{if(!lastResult)return;const blob=new Blob([JSON.stringify(lastResult,null,2)],{type:'application/json'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='flashscore_scan_report.json';a.click();URL.revokeObjectURL(url);});
</script></main></body></html>'''


def check_token(provided: str | None) -> None:
    if SCAN_TOKEN and not hmac.compare_digest(provided or "", SCAN_TOKEN):
        raise HTTPException(status_code=401, detail="Missing or invalid X-Scan-Token.")


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    return PAGE


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "SolveEase FlashScore Feed Scanner",
        "mode": "semi_automatic_user_supplied_feed",
        "scan_token_required": bool(SCAN_TOKEN),
        "max_feed_bytes": MAX_FEED_BYTES,
        "decision_policy": "eligibility_gate_before_prediction_rules",
        "minimum_home_win_odds": MIN_ODDS,
        "verified_professional_competition_allowlist": list(TRUSTED_COMPETITIONS),
        "odds_market_used": "HOME_WIN_1X2",
        "prediction_markets_deferred": ["1X", "12", "OVER_1_5"],
        "note": "Only Home Win odds are checked at pre-prediction eligibility; 1X, 12 and Over 1.5 are deferred to the predictive engine.",
    }


@app.post("/scan")
async def scan(
    request: Request,
    date: str | None = None,
    x_scan_token: str | None = Header(default=None),
) -> JSONResponse:
    check_token(x_scan_token)
    raw_bytes = await request.body()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Feed body is empty.")
    if len(raw_bytes) > MAX_FEED_BYTES:
        raise HTTPException(status_code=413, detail=f"Feed exceeds {MAX_FEED_BYTES} bytes.")
    if date:
        try:
            datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(status_code=422, detail="date must use YYYY-MM-DD.")
    raw = raw_bytes.decode("utf-8-sig", errors="replace")
    fixtures, metadata = parse_feed(raw, date)
    fixtures = apply_pre_prediction_eligibility(fixtures)
    decisions: dict[str, int] = {}
    statuses: dict[str, int] = {}
    for fixture in fixtures:
        decisions[fixture["decision"]] = decisions.get(fixture["decision"], 0) + 1
        status = str(fixture.get("status") or "UNKNOWN")
        statuses[status] = statuses.get(status, 0) + 1
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "feed_metadata": metadata,
        "fixtures_extracted": len(fixtures),
        "prediction_pending": sum(1 for f in fixtures if f.get("prediction_status") == "PENDING"),
        "eligibility_counts": {
            "PASS": sum(1 for f in fixtures if f.get("eligibility") == "PASS"),
            "REVIEW": sum(1 for f in fixtures if f.get("eligibility") == "REVIEW"),
            "EXCLUDED": sum(1 for f in fixtures if f.get("eligibility") == "EXCLUDED"),
        },
        "minimum_home_win_odds": MIN_ODDS,
        "verified_professional_competition_allowlist": list(TRUSTED_COMPETITIONS),
        "odds_market_used": "HOME_WIN_1X2",
        "prediction_markets_deferred": ["1X", "12", "OVER_1_5"],
        "decision_counts": decisions,
        "status_counts": statuses,
        "fixtures": fixtures,
        "important_limit": (
            "Pre-prediction eligibility checks disallowed competition markers, verified senior-professional "
            "competition identity and Home Win odds >= 1.25 only. The first value in odds_1x2 is Home Win. "
            "1X, 12 and Over 1.5 are deferred to the predictive engine. Explicitly unreliable competitions are excluded; missing reliability metadata is not automatically treated as unreliable. Verified last-five "
            "form, goals, standings, goal difference and shot data are still required "
            "before prediction decisions. Unknown league status or reliability remains REVIEW."
        ),
    }
    return JSONResponse(report)
