# SolveEase FlashScore Feed Scanner — semi-automatic deployment

## What this build does
- Hosts a phone-friendly paste-and-scan page at `/`.
- Accepts a user-supplied FlashScore text feed at `POST /scan`.
- Extracts fixtures using the existing parser and returns JSON results.
- Provides `/health` for Render health checks.
- Uses an optional generated `SCAN_TOKEN` to protect the scan endpoint.
- Runs a GitHub Actions syntax/parser smoke test on pushes and pull requests.

## Important scanner limitation
This is a fixture-feed parser and deployment wrapper, not a complete statistical prediction engine. A FlashScore fixture list does not supply the user's last-five form, goals scored/conceded averages, shot conversion, standings or goal difference. Consequently, parsed upcoming fixtures remain `REVIEW`; the app does not invent statistics or mark fixtures `PASS`. The full shot-based Rules 7–8 also need to be supplied precisely before implementation. Do not treat the existing optional weighted routine as a replacement for the user's specified core rules.

## Deploy from a phone
1. Create a GitHub repository and upload the contents of this folder (not the enclosing folder).
2. In Render, choose **New + → Blueprint**, connect that GitHub repository, and deploy the detected `render.yaml`.
3. Render generates `SCAN_TOKEN` automatically. Keep it private. If you change it, update the Render environment variable and redeploy.
4. Open the Render service URL. Paste copied FlashScore text and scan. If the token is enabled, enter the `SCAN_TOKEN` value from the Render service's Environment settings.
5. Download the returned JSON report for your records.

## Endpoints
- `GET /` — paste-feed web page
- `GET /health` — service status
- `POST /scan` — raw UTF-8 text body; optional query `?date=YYYY-MM-DD`; send token in `X-Scan-Token`
- `GET /docs` — interactive API documentation

## Local run
```bash
python -m pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 8000
```

## Storage and costs
This version returns each scan directly to the browser and does not claim permanent server-side history. Render's ordinary local filesystem can be ephemeral; save the downloaded JSON locally or add a persistent database only if required and available on the chosen plan. GitHub Actions tests the code; it does not fetch FlashScore data.

## Data and site terms
The operator supplies the text feed manually. This build does not scrape FlashScore or bypass access controls. Use data in accordance with the source's terms and applicable rights.
