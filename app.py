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
    version="1.0.0",
    description=(
        "Semi-automatic parser for user-supplied FlashScore text feeds. "
        "A fixture-only feed cannot verify performance rules or produce PASS decisions."
    ),
)

SCAN_TOKEN = os.getenv("SCAN_TOKEN", "").strip()
MAX_FEED_BYTES = int(os.getenv("MAX_FEED_BYTES", "500000"))

PAGE = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SolveEase · FlashScore Scanner</title>
<style>
:root{color-scheme:light}*{box-sizing:border-box}body{font:15px system-ui,sans-serif;max-width:900px;margin:20px auto;padding:0 12px;background:#f5f7fa;color:#17202a}main{background:#fff;padding:18px;border:1px solid #dce1e7;border-radius:14px}h1{font-size:1.45rem;margin:0 0 8px}h2{font-size:1.1rem;margin:22px 0 10px}textarea,input{width:100%;padding:12px;margin:7px 0 14px;border:1px solid #b9c2cc;border-radius:8px;font:inherit}textarea{min-height:190px;resize:vertical}button{padding:10px 14px;border:0;border-radius:8px;background:#17202a;color:#fff;font-weight:600;margin:3px 5px 3px 0}button:disabled{opacity:.45}.secondary{background:#e8edf2;color:#17202a}.warn{background:#fff5d8;padding:11px;border-radius:8px;margin:14px 0}.muted{color:#596575;font-size:.88rem}.summary{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:14px 0}.stat{background:#f1f4f7;border-radius:9px;padding:12px}.stat strong{display:block;font-size:1.55rem;line-height:1.2}.stat span{font-size:.78rem;color:#536171}.table-wrap{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:.88rem}th,td{text-align:left;padding:9px 7px;border-bottom:1px solid #e5e9ee;vertical-align:top}th{color:#526071;font-weight:600}.pill{display:inline-block;padding:3px 8px;border-radius:20px;background:#edf0f3;font-size:.76rem;font-weight:700}.pill.review{background:#fff1c7}.pill.exclude,.pill.reject{background:#fbe2e2}.toolbar{display:flex;gap:6px;flex-wrap:wrap;margin:10px 0}.toolbar button.active{outline:2px solid #65758a}details{margin-top:4px}summary{cursor:pointer;color:#465568;font-size:.8rem}#empty{padding:18px;text-align:center;color:#667085;background:#f7f8fa;border-radius:8px}.error{color:#a12626;white-space:pre-wrap}.fixture-name{min-width:190px}
@media(max-width:560px){.summary{grid-template-columns:repeat(2,minmax(0,1fr))}main{padding:14px}body{margin:10px auto}th,td{padding:8px 5px}}
</style></head><body><main>
<h1>SolveEase · FlashScore Scanner</h1>
<p>Paste copied FlashScore fixture text below. The scanner extracts fixtures and reports which records need verified statistics.</p>
<div class="warn"><b>Important:</b> Fixture text does not contain last-five form, goals averages, shot conversion, standings or goal difference. Fixture-only records remain REVIEW, never PASS.</div>
<label for="token">Scan token (only if configured by the administrator)</label><input id="token" type="password" autocomplete="off" placeholder="Enter SCAN_TOKEN">
<label for="feed">FlashScore text feed</label><textarea id="feed" placeholder="Paste the copied FlashScore text here..."></textarea>
<label for="date">Optional fixture date override</label><input id="date" type="date">
<button id="run">Scan feed</button> <button id="download" class="secondary" disabled>Download full JSON</button>
<section id="output" hidden>
<h2>Scan summary</h2><div class="summary" id="summary"></div>
<p class="muted" id="meta"></p>
<h2>Fixtures</h2>
<div class="toolbar" id="filters">
<button class="secondary active" data-filter="ALL">All</button><button class="secondary" data-filter="REVIEW">Review</button><button class="secondary" data-filter="REJECT">Reject</button><button class="secondary" data-filter="EXCLUDE">Exclude</button>
</div>
<div class="table-wrap"><table><thead><tr><th>Fixture</th><th>Competition</th><th>Kickoff</th><th>Status</th></tr></thead><tbody id="rows"></tbody></table></div>
<div class="toolbar"><button id="more" class="secondary" hidden>Show more</button><span id="shown" class="muted"></span></div>
</section>
<div id="empty">Waiting for a feed.</div><p id="error" class="error"></p>
<script>
let lastResult=null, activeFilter='ALL', showAll=false;
const $=id=>document.getElementById(id);
function esc(value){return String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function render(){
 if(!lastResult)return;
 const fixtures=Array.isArray(lastResult.fixtures)?lastResult.fixtures:[];
 const counts=lastResult.decision_counts||{};
 const stats=[['Fixtures scanned',lastResult.fixtures_extracted??fixtures.length],['Review',counts.REVIEW||0],['Rejected',counts.REJECT||0],['Excluded',counts.EXCLUDE||0]];
 $('summary').innerHTML=stats.map(([label,value])=>`<div class="stat"><strong>${esc(value)}</strong><span>${esc(label)}</span></div>`).join('');
 const md=lastResult.feed_metadata||{};
 $('meta').textContent=`Date: ${md.feed_date||'not detected'} · Duplicates removed: ${md.duplicate_fixtures_removed||0} · Unparsed time lines: ${(md.unparsed_time_lines||[]).length}`;
 const filtered=fixtures.filter(f=>activeFilter==='ALL'||f.decision===activeFilter);
 const visible=showAll?filtered:filtered.slice(0,10);
 $('rows').innerHTML=visible.map((f,i)=>`<tr><td class="fixture-name"><b>${esc(f.home_team)} vs ${esc(f.away_team)}</b><details><summary>Why ${esc(f.decision||'REVIEW')}?</summary><div class="muted">${esc(f.reason||'No reason supplied.')}</div></details></td><td>${esc(f.competition)}</td><td>${esc(f.kickoff_local)}</td><td><span class="pill ${String(f.decision||'').toLowerCase()}">${esc(f.decision||'REVIEW')}</span></td></tr>`).join('');
 $('more').hidden=filtered.length<=10||showAll;
 $('shown').textContent=filtered.length?`Showing ${visible.length} of ${filtered.length} matching fixtures.`:'No fixtures match this filter.';
 if(!visible.length)$('rows').innerHTML='<tr><td colspan="4"><div id="empty">No matching fixtures.</div></td></tr>';
 $('output').hidden=false;$('empty').hidden=true;
}
$('run').addEventListener('click',async()=>{
 const feed=$('feed').value;if(!feed.trim()){$('error').textContent='Paste a feed first.';return;}
 $('error').textContent='';$('empty').hidden=false;$('empty').textContent='Scanning…';$('output').hidden=true;$('run').disabled=true;
 try{const headers={'Content-Type':'text/plain; charset=utf-8'};const token=$('token').value;if(token)headers['X-Scan-Token']=token;const date=$('date').value;const response=await fetch(date?('/scan?date='+encodeURIComponent(date)):'/scan',{method:'POST',headers,body:feed});const data=await response.json();if(!response.ok)throw new Error(data.detail||'Request failed');lastResult=data;activeFilter='ALL';showAll=false;document.querySelectorAll('#filters button').forEach(b=>b.classList.toggle('active',b.dataset.filter==='ALL'));$('download').disabled=false;render();}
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
        "decision_policy": "fixture_only_feed_never_passes",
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
    decisions: dict[str, int] = {}
    statuses: dict[str, int] = {}
    for fixture in fixtures:
        decisions[fixture["decision"]] = decisions.get(fixture["decision"], 0) + 1
        statuses[fixture["status"]] = statuses.get(fixture["status"], 0) + 1
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "feed_metadata": metadata,
        "fixtures_extracted": len(fixtures),
        "decision_counts": decisions,
        "status_counts": statuses,
        "fixtures": fixtures,
        "important_limit": (
            "Fixture text alone cannot verify last-five form, goals scored/conceded, "
            "shot conversion, league position or goal difference. No fixture is marked PASS. "
            "A verified statistics join and the complete user-approved rule set are required."
        ),
    }
    return JSONResponse(report)
