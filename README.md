# GradMatch MVP

A small Flask + SQLite application for private, per-user resume profiles, job discovery and application tracking. It ingests the four public Markdown lists in `speedyapply/2027-SWE-College-Jobs` (USA/international internships and new-grad lists). Listings have actual application links where available, source links, location, salary when supplied, and distinct discovered/seen/verified timestamps. Source “age” is retained separately; the list does not provide an exact posting date or job description.

## Run locally

```sh
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python app.py
```
Open http://localhost:5000, create an account, set profile and upload PDF/DOCX, then run discovery. SQLite data is under `instance/`; resume files are under `uploads/` and are excluded from Git. Do not deploy with the development secret; set `SECRET_KEY` to a random value. Set `AI_API_KEY` (OpenAI-compatible chat completions API), optionally `AI_BASE_URL` and `AI_MODEL`, to enable AI analysis. Without credentials matching uses a conservative keyword-based relevance estimate and explicitly flags absent job descriptions/eligibility for manual review; it is not silently presented as AI.

## Daily automation / deployment

Deploy as a persistent Flask web service with a persistent disk for `DATABASE` and `UPLOAD_FOLDER`. Set the environment variables from `.env.example`. Configure your platform's daily cron/scheduled request to `GET /cron` with `Authorization: Bearer $CRON_SECRET`. On platforms without cron, use an external scheduler (e.g. GitHub Actions cron) to make that authenticated request. Daily refresh only closes/updates listings represented as returned; failed source retrieval never closes historical listings. For a small friend group this is intentionally single-process SQLite; use managed Postgres/private object storage before scaling or running concurrent workers.

## Limitations

The reference repo provides a title/location/apply destination and age, but not full descriptions or exact posting dates. Those fields remain unknown rather than invented. Remote geographic eligibility can’t be confirmed from this feed. Source application destinations are retained as supplied and unavailable destinations are flagged. The current matching pipeline caches per-user/job matches; profile/job change reanalysis and additional ATS sources are future work. SQLite user filtering is enforced by application queries, not database row-level security. Resume uploads are private by account-controlled endpoints (no public resume route), but local storage is not encrypted at rest; use a private encrypted persistent volume. Run `python -m unittest discover -s tests` for parser tests.
