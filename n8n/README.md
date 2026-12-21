# n8n for JobPilot

n8n connects JobPilot to Gmail. It runs locally in Docker and is reachable only from this PC at http://localhost:5678.

| Workflow | What it does | Gmail access |
|---|---|---|
| `gmail-job-alerts.json` | Every hour, and when you press **Check now** on the board (webhook `check-alerts`), reads emails labelled `JobAlerts` from the last 2 days and sends each one to `POST /api/jobs/ingest-email`. JobPilot pulls out the job links and skips links it already has, so frequent runs cost nothing extra. | Read only. Nothing in Gmail is changed. |
| `create-draft.json` | Webhook `create-draft`: makes a Gmail draft with the tailored CV attached. | Creates drafts. **Never sends.** |
| `notify.json` | Webhook `notify`: emails your own address when a job needs a pasted job description, has questions for you, or is ready for review, and once a day when the watchlist finds new matches. | Sends only to you. |
| `watchlist.json` | Every hour, calls `POST /api/watchlist/check`. JobPilot runs the check at most once a day (the first call that day wins), so a PC started late still gets that day's check. It checks the careers pages of the companies on the Watchlist page and adds matching jobs as `new`. | None. |

The webhooks and the ingest endpoints check a shared secret in the `X-JobPilot-Secret` header. The secret lives in the project's `.env` (`JOBPILOT_N8N_WEBHOOK_SECRET`) and in an n8n credential. It is never in the workflow files.

## 1. Start n8n

```powershell
cd jobpilot   # the project folder
docker compose -f n8n/docker-compose.yml up -d
```

Open http://localhost:5678 and create the local owner account. That account only exists on this PC.

The workflows are already imported. To import them again after changing a file:

```powershell
docker exec jobpilot-n8n n8n import:workflow --input=/workflows/gmail-job-alerts.json
docker exec jobpilot-n8n n8n import:workflow --input=/workflows/create-draft.json
docker exec jobpilot-n8n n8n import:workflow --input=/workflows/notify.json
docker exec jobpilot-n8n n8n import:workflow --input=/workflows/watchlist.json
```

## 2. Google sign-in for Gmail (once, free)

1. Go to https://console.cloud.google.com, create a project such as `jobpilot-n8n`.
2. **APIs & Services → Library**: enable the **Gmail API**.
3. **APIs & Services → OAuth consent screen**: choose **External**, fill in the app name and your email, and add your Gmail address as a **test user**.
4. **APIs & Services → Credentials → Create credentials → OAuth client ID**:
   - Application type: **Web application**
   - Authorized redirect URI: `http://localhost:5678/rest/oauth2-credential/callback`
5. Copy the client ID and client secret.
6. In n8n: **Credentials → Add credential → Gmail OAuth2 API**, paste both, click **Sign in with Google** and allow access.

While the consent screen is in **Testing** mode, Google expires the sign-in after 7 days. To avoid signing in again every week, click **Publish app** on the consent screen. For your own account, Google shows an "unverified app" warning once, and you continue through it.

## 3. The secret credential

In n8n: **Credentials → Add credential → Header Auth**:

- Name: `X-JobPilot-Secret`
- Value: the value of `JOBPILOT_N8N_WEBHOOK_SECRET` in the project's `.env`

## 4. Connect the workflows

Open each workflow and pick the credentials:

| Workflow | Node | Credential |
|---|---|---|
| Gmail job alerts | Read job alerts | Gmail OAuth2 |
| Gmail job alerts | Send to JobPilot | Header Auth |
| Gmail job alerts | Check now webhook | Header Auth |
| create Gmail draft | Create draft webhook | Header Auth |
| create Gmail draft | Create Gmail draft | Gmail OAuth2 |
| notify me | Notify webhook | Header Auth |
| notify me | Email me | Gmail OAuth2 |
| watchlist | Check watchlist | Header Auth |

In **notify me → Email me**, replace `YOUR_OWN_GMAIL_ADDRESS` with your address.

Then switch each workflow to **Active**.

n8n only runs while Docker Desktop is running, and its calls only land while the JobPilot backend is running. A run that finds the backend off fails and is simply repeated the next hour; no alert is lost, because each run reads the last 2 days.

## 5. The JobAlerts label

In Gmail, create the label `JobAlerts` and a filter that applies it to job alert emails, for example:

```
from:(jobalerts-noreply@linkedin.com OR alert@indeed.com OR noreply@stepstone.de OR jobs@xing.com)
```

JobPilot reads links from LinkedIn, Indeed, StepStone, XING, Glassdoor, Greenhouse, Lever, Ashby, Personio, SmartRecruiters and Workday. Other links in the emails are ignored. Tracking links are unwrapped when the real link is written inside them.

StepStone alerts only contain `click.stepstone.de` tracking links. For those, JobPilot opens only the links whose text is a job title (at most 10 per email), reads where they point and keeps the `stepstone.de/stellenangebote--...` address without its query. It never loads the job page, and never opens buttons such as "Ich bin interessiert" or "Diesen Job melden", sign-in, settings or unsubscribe links. StepStone counts each one as a click. To turn this off, set `JOBPILOT_ALERT_RESOLVE_STEPSTONE=false` in `.env`.

The alerts workflow does not save data from successful runs, because the emails contain sign-in links. If you imported it before this change, set this in n8n: open the workflow, **⋯ → Settings**, then **Save successful production executions: Do not save** and **Save manual executions: Do not save**.

## 6. Check it

With the backend running (`jp_env\Scripts\python -m uvicorn app.main:app --app-dir backend`):

- **Alerts**: open *Gmail job alerts* and click **Execute workflow**. New jobs appear on the board with source `gmail`.
- **Drafts**: on a job in review, click **Create Gmail draft**. The draft appears in Gmail with the CV attached.
- **Notifications**: the next time a job reaches `needs_jd`, `needs_input` or `review`, you get an email. To turn them off, set `JOBPILOT_NOTIFY_ENABLED=false` in `.env`.

If n8n is stopped, JobPilot keeps working: drafts stay "pending" and can be created again from the job page, and missed notifications are only logged.

## Stop or update n8n

```powershell
docker compose -f n8n/docker-compose.yml down     # stop (data is kept in the n8n_data volume)
```

The image is pinned to n8n 3.5.8 in `docker-compose.yml`. To update, change the tag, then run `pull` and `up -d`.
