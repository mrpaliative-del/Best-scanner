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
body{font:16px system-ui,sans-serif;max-width:900px;margin:24px auto;padding:0 14px;background:#f7f8fa;color:#17202a}
main{background:white;padding:20px;border:1px solid #ddd;border-radius:12px}textarea,input{box-sizing:border-box;width:100%;padding:12px;margin:8px 0 16px;border:1px solid #bbb;border-radius:8px;font:inherit}textarea{min-height:260px}button{padding:12px 18px;border:0;border-radius:8px;background:#17202a;color:white;font-weight:600}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f1f3f5;padding:12px;border-radius:8px}small{color:#555}.warn{background:#fff5d8;padding:12px;border-radius:8px}
</style></head><body><main>
<h1>SolveEase · FlashScore Scanner</h1>
<p>Paste copied FlashScore fixture text below. The scanner extracts fixtures and reports which records need verified statistics.</p>
<div class="warn"><b>Important:</b> A fixture list does not contain the last-five form, goals averages, shot conversion, standings or goal difference needed to evaluate your full rules. Fixture-only records remain REVIEW, never PASS.</div>
<label for="token">Scan token (only if configured by the administrator)</label><input id="token" type="password" autocomplete="off" placeholder="Enter SCAN_TOKEN">
<label for="feed">FlashScore text feed</label><textarea id="feed" placeholder="Paste the copied FlashScore text here..."></textarea>
<label for="date">Optional fixture date override (YYYY-MM-DD)</label><input id="date" type="date">
<button id="run">Scan feed</button> <button id="download" disabled>Download JSON</button>
<h2>Result</h2><pre id="result">Waiting for a feed.</pre>
<script>
let lastResult=null;
const result=document.getElementById('result');
document.getElementById('run').addEventListener('click',async()=>{
 const feed=document.getElementById('feed').value;
 if(!feed.trim()){result.textContent='Paste a feed first.';return;}
 result.textContent='Scanning…';
 try{
  const headers={'Content-Type':'text/plain; charset=utf-8'};
  const token=document.getElementById('token').value;
  if(token) headers['X-Scan-Token']=token;
  const date=document.getElementById('date').value;
  const url=date?('/scan?date='+encodeURIComponent(date)):'/scan';
  const response=await fetch(url,{method:'POST',headers,body:feed});
  const data=await response.json();
  if(!response.ok) throw new Error(data.detail||'Request failed');
  lastResult=data; result.textContent=JSON.stringify(data,null,2);
  document.getElementById('download').disabled=false;
 }catch(e){result.textContent='Scan failed: '+e.message;}
});
document.getElementById('download').addEventListener('click',()=>{
 if(!lastResult)return;
 const blob=new Blob([JSON.stringify(lastResult,null,2)],{type:'application/json'});
 const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='flashscore_scan_report.json';a.click();URL.revokeObjectURL(url);
});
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
