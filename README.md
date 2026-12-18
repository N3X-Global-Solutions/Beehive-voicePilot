# Sarvam Voice Agents prototype

Create clients. Each client gets its own voice agent, created in the same step: prompt, greeting, language, voice, tools and limits are all stored in **our** database. No Sarvam dashboard setup is needed.
Each call runs a [Pipecat](https://github.com/pipecat-ai/pipecat) pipeline: **Sarvam Saaras v4 realtime STT → `sarvam-105b-conversations` → Bulbul v4 Flash TTS**. You can test in the browser, by text chat, or with real phone calls (Twilio / Exotel). Latency and cost are measured on every turn.

```
backend/                 FastAPI + Pipecat, managed with uv
  app/main.py            app wiring: middleware, routers, serves the built UI
  app/api/               HTTP/WebSocket routes, one module per area
                         (auth, meta, clients, testing, live calls, call history)
  app/core/              settings (.env), database models, session security
  app/agents/            agent config model, voice catalog, HTTP tools
  app/voice/             the call pipeline (STT → LLM → TTS), metrics, text shaping
  app/telephony/         Twilio / Exotel / Plivo dialing, call matching, clients' own numbers
  scripts/e2e_test.py    end-to-end test that plays the caller
frontend/                React + Vite + TypeScript (imports use the @/ alias for src/)
  src/app/               auth gate, app shell (sidebar, top bar), hash routes
  src/components/        shared UI: icons, badges, tabs, fields, theme toggle
  src/features/          one folder per area: auth, overview, agents (+ config tabs),
                         clients, calls, testing (voice / chat / phone playground), settings
  src/lib/               API client, formatting, colour tones
  src/styles/            tokens → base → components → layout → pages
deploy/nginx-site.conf   Nginx site for voicepilot.n3xglobalsolutions.com (HTTPS via certbot)
deploy/Caddyfile         optional bundled HTTPS proxy, for a server without Nginx
Dockerfile, docker-compose.yml
docs/                    deployment guides, research and costs, design references
```

## 1. Run it locally (browser calls)

Needs Python 3.12 + [uv](https://docs.astral.sh/uv/) and Node 20+.

```bash
cp .env.example .env          # then put your SARVAM_API_KEY in .env

# terminal 1: backend on :7860
cd backend
uv sync
uv run uvicorn app.main:app --port 7860

# terminal 2: frontend on :5173 (proxies /api to :7860)
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 and sign in with the admin account (`ADMIN_EMAIL` / `ADMIN_PASSWORD` in `.env`; the defaults are in `.env.example`). Then: **Onboard client** (sidebar) → company, portal login, first agent, phone number (optional) → **Create client** → **Test the agent** → in the **Playground** panel, press the call button (allow the microphone).

All `/api` routes need a signed-in session, except the telephony webhooks (`/telephony/*`, `/ws/telephony*`) and the demo tool (`/api/demo/order-status`).

### Admin and client logins

Two kinds of account sign in on the same page:

| | Administrator | Client login |
|---|---|---|
| Who | `ADMIN_EMAIL` / `ADMIN_PASSWORD` in `.env` | a row per login, created by the admin (Clients → ⚙ → Portal access) |
| Sees | every client, agent, number and call; usage & credits; server settings | only its own client's agents, phone numbers and calls |
| Can | onboard and delete clients, manage logins, choose providers, set rates | edit and test its agents, add agents, manage its own numbers, change its password |
| Never sees | | provider names, costs, credits, other clients |

The server enforces this, not just the UI: client logins may call only the routes listed in `CLIENT_ROUTES` (`backend/app/core/security.py`), and each of those checks the record belongs to the login's client (`backend/app/api/deps.py`). New `/api` routes are admin-only until added there.

**Existing clients get a login automatically.** The first time the server starts with this version, every client that has no login gets one with a placeholder email (`<client-name>@voicepilot.local`) and a generated password. Both show on **Clients → Portal access**: change the email to the client's real one and share the sign-in with **Copy sign-in details**. The password stays visible to the admin until the client changes it in Settings. **Reset password** or **Disable** signs the client out at once. This seeding runs once per database, so a login you delete stays deleted.

### Lists and live updates

- **A page at a time.** Call logs (and an agent's *Call logs* tab), Leads, Campaigns, a campaign's leads and the WhatsApp message log load the first page (50 rows; 24 campaign cards) and the next as you scroll near the end. The list endpoints return slim rows with a cursor for the next page (`backend/app/api/paging.py`), and search and filters run on the server. Counts come from their own small endpoints (`GET /api/leads/counts`, `GET /api/clients/<id>/whatsapp/counts`). Opening a call fetches everything about it from `GET /api/calls/<id>`.
- **Live, without polling.** Each open tab keeps one Server-Sent Events stream, `GET /api/events` (`backend/app/core/events.py`). When a call, lead, campaign, campaign lead, call-me-back tap or WhatsApp message is saved, the stream says which one changed, and the page fetches just those rows. New rows appear at the top (or behind a "1 new …" button if you've scrolled down) and changed rows update in place. Counts, a campaign's figures and an open lead refresh once per burst of changes. A save that touches more than 100 rows at once (a CSV import, a CRM sync) sends a single "refresh" instead of one notice per row. Client logins hear only about their own data. A hidden tab stops fetching and catches up when shown again; if the stream drops, the page checks every 30 s until it reconnects.
- **One process.** The live updates live in the app's memory, which fits the single uvicorn worker this app runs. Running more workers would need Redis or Postgres `LISTEN/NOTIFY` in between. A proxy in front must not buffer `/api/events`; `deploy/nginx-site.conf` already turns buffering off, and Caddy streams it by itself.

Single-server alternative: `cd frontend && npm run build`. The backend then serves the UI at http://localhost:7860.

### Leads, campaigns and knowledge base (client portal)

These three pages are the client's own (the administrator doesn't see them in the sidebar):

- **Leads**: the people the client's agents call. Import a CSV (phone plus any columns), add by hand; inbound callers on the client's own numbers are added automatically. Phone number is the key (one lead per number per client), and numbers without a country code are taken as Indian. Statuses: new → queued → calling → answered / no answer / unreachable, plus a do-not-call flag.
- **Campaigns**: call the client's **new** leads (never called before) with one agent, from one of the client's own numbers, inside calling hours (India time), a few calls at a time, retrying no-answer and busy calls. Old leads are left out automatically, and re-importing a lead never resets it to new ("Mark as new" does, on purpose). Three dial errors in a row pause the campaign with the reason. The runner lives in the app process (`app/outreach/campaigns.py`).
- **Knowledge base**: text, PDF / Word / text files, or a web page. Up to `KB_PROMPT_CHARS` (about 4,000 words) per agent goes into the prompt in full; beyond that the agent gets a `search_knowledge_base` tool. Only the **extracted text** is stored, in the database (`knowledgedoc` table); the uploaded file itself isn't kept.

Every call also gets:
- **Variables** in the greeting and prompt: `{{first_name}}`, `{{name}}`, `{{phone}}`, `{{email}}` and any imported column; `{{first_name|there}}` gives a fallback.
- **After-call analysis**: a summary, an outcome (interested, call back, not interested, do not call, wrong number, no decision) and the agent's own capture fields (agent → Behaviour → After the call). It is saved on the call and the lead; it costs one small AI-model request per answered call.
- **Final status for unanswered calls**: outbound calls pass a signed status-callback URL (`/telephony/status/<call id>`) to Exotel, Plivo or Twilio, so no-answer and busy are recorded. A call still "dialing" after 150 s is marked not answered anyway.

URLs that clients enter (tool URLs, knowledge-base pages) must be public: requests to this server, localhost or private networks are refused (`app/core/netguard.py`; set `ALLOW_PRIVATE_TOOL_URLS=true` only for local development).

### WhatsApp follow-ups after campaign calls (client portal: WhatsApp)

Each client connects its **own** WhatsApp Business number on Meta's WhatsApp Cloud API: its WhatsApp Business Account ID, phone number ID and an access token (best a permanent System User token with `whatsapp_business_messaging` and `whatsapp_business_management`; the temporary token on Meta's API Setup expires after 24 hours). Saving checks them with Meta and lists the account's message templates; the token is stored encrypted and never sent to the browser.

- **Templates**: approved templates are listed with what fills each variable (`{{1}}` or named), a media header's link and a dynamic link button's ending: text with the lead's `{{variables}}` plus `{{business_name}}` and `{{callback_time}}`, e.g. `{{first_name|there}}`. A test send goes to any number. Authentication templates and some special formats (location headers, flows, catalogs, carousels) can't be sent.
- **Per campaign** (when creating it, or Campaign → WhatsApp follow-ups → Edit): a template for each call ending: **not answered** (no answer or busy, or picked up and nobody spoke; sent once every try is used, or after the first missed call), **interested**, **call back**, **not interested**, **no decision**. Do not call and wrong number are left out on purpose, and do-not-call leads never get a message.
- At most one message per outcome per lead per campaign, only for real phone calls. A background worker sends them within seconds and retries when Meta is busy; the WhatsApp page logs every message with its status and Meta's reason when one fails (Retry is there).
- "Sent" means Meta accepted the message. Delivery and read receipts (and numbers that turn out not to be on WhatsApp) come through Meta's webhook: in the Meta app, set the Callback URL and Verify token shown on the WhatsApp page, subscribe the **messages** field, save the App secret on the WhatsApp page, and publish the app (an unpublished app only gets the dashboard's test events). `WHATSAPP_GRAPH_VERSION` (default `v24.0`) sets Meta's API version.
- **Call-me-back buttons** (`app/outreach/callbacks.py`): when a campaign's template has quick-reply buttons (e.g. "Interested", "Not interested", "Stop"), the campaign can act on taps (WhatsApp follow-up → *Act on button taps*). Per button: call them back, mark them not interested, stop calling them (do not call), or nothing. For call-backs the campaign also chooses: taps outside calling hours wait for them (the reply says when, `{{call_time}}`) or are called right away; how many days after the message a tap still gets a call (later ones aren't called, and Slack is told); calls per tap and the wait between them; the text replies (plain WhatsApp text, allowed for 24 hours after a tap) and, optionally, the agent's first words. Callbacks use the campaign's agent and number, go before its other leads within the same limits, and still go out after it completed or was cancelled; while it's paused they wait. Do-not-call leads are never called back, one tap gets one callback, and the agent is told on the call that they asked for it on WhatsApp. They show on the campaign page under *Call-me-back taps*, where a waiting one can be cancelled.

### Integrations: Zoho CRM, HubSpot, Salesforce, Bitrix24, Google Sheets, Google Calendar, Calendly, Slack, custom tools and webhooks (client portal)

Clients connect their own accounts on **Integrations** (sidebar → Connect). N3X registers one OAuth app per provider; set its keys in `.env` (`ZOHO_CLIENT_ID/SECRET`, `HUBSPOT_CLIENT_ID/SECRET`, `SALESFORCE_CLIENT_ID/SECRET`, `GOOGLE_CLIENT_ID/SECRET`, `CALENDLY_CLIENT_ID/SECRET`, `OAUTH_REDIRECT_BASE`, see `.env.example`) and register the redirect URLs listed there. A provider without keys shows "Not set up on this server yet".

- **Zoho CRM**: leads are imported every `SYNC_INTERVAL_SECS` (and on "Sync now"). On the first import, leads already in Zoho arrive as "Already in CRM" and are never called automatically; leads created in Zoho afterwards with a "new" status (default: none / Not Contacted) arrive as **new**. After each call, the Lead Status is updated from the outcome, the AI summary is added as a Note, and captured details go to the Zoho fields the client mapped.
- **HubSpot**: contacts come in from either **all contacts** (new ones whose Lead status is one the client ticks, default none / New) or **one HubSpot list**, which then works as the call queue (contacts added to it are new). Existing contacts and list members arrive as "Already in CRM" unless the client chooses to call recent ones. Company, job title, city, state, country, website, Lead status and any extra HubSpot fields the client picks become `{{variables}}`. After each call (each step once, even when retried):
  - the call is logged on the contact's timeline (outcome, AI summary, duration, numbers);
  - the Lead status is set from the outcome, and captured details go to the contact fields the client mapped;
  - VoicePilot's own contact properties (last outcome, summary, last called, attempts, call-back time, appointment) are kept up to date in a "VoicePilot" property group, for HubSpot filters, lists and reports;
  - a follow-up task for the contact owner (default: interested and call-back), and optionally a deal in a chosen pipeline and stage for interested contacts with no deal yet;
  - inbound callers and leads added in VoicePilot are matched to a contact by phone or email, or added as a contact after an answered call (client can turn this off).

  Imports run every `SYNC_INTERVAL_SECS` and on "Sync now". Each lead links to its HubSpot record. (`/api/integrations/hubspot/webhook` accepts signed HubSpot webhooks and imports about 30 s later, but HubSpot's new developer platform only allows webhook components on private static-auth apps, not on an OAuth app for many clients.)
- **Salesforce**: leads come in from either **all open leads** (new ones whose Lead Status is one the client ticks, default the org's default status, usually "Open - Not Contacted") or **one Salesforce campaign** (leads and contacts), which then works as the call queue (people added to it are new). Existing leads and campaign members arrive as "Already in CRM" unless the client chooses to call recent ones; records ticked **Do Not Call** in Salesforce are marked do-not-call and never called. Company, title, city, state, country, website, lead source, industry, Lead Status and any extra Lead fields the client picks become `{{variables}}`. After each call (each step once, even when retried):
  - the call is logged as a completed **Call** activity (Task) on the lead or contact: outcome, AI summary, duration, direction;
  - the Lead Status is set from the outcome, interested leads can be rated **Hot**, **Do Not Call** is ticked when a caller asks, and captured details go to the Lead fields the client mapped;
  - VoicePilot's own details (last outcome, summary, last called, attempts, call-back time, appointment) go into Lead fields the client picks (e.g. custom fields their admin adds), for reports and list views;
  - a follow-up task for the record owner (default: interested and call-back), due the next working morning with a reminder; in campaign mode the campaign member status is updated too (e.g. "Responded");
  - inbound callers and leads added in VoicePilot are matched to a lead or contact by phone or email, or added as a new lead after an answered call (client can turn this off). If both HubSpot and Salesforce are connected, such callers go to the one connected first.

  A lead converted in Salesforce keeps getting its calls logged, on the contact it became. Fields Salesforce refuses on a write (a picklist value it doesn't allow, a field the user can't edit) are skipped and noted in Activity rather than failing the whole write-back. Imports run every `SYNC_INTERVAL_SECS` and on "Sync now" (no webhooks); each lead links to its Salesforce record.
- **Bitrix24** (no app, no sign-in, nothing to set up on the server): the client creates an **inbound webhook** in its own Bitrix24 (Developer resources → Other → Inbound webhook) with the permissions **CRM** (required), **Telephony** (call log) and **Users** (choosing who gets follow-ups), and pastes its URL on the Bitrix24 card. VoicePilot checks it (reachable, accepted, CRM permission) before saving; the URL is stored encrypted and never sent back to the browser. Records come in from either **leads** (new ones whose status the client ticks, default "Unprocessed") or **deals in one pipeline** (new ones in the stages the client ticks; the phone is the deal's contact's, else its company's). Existing records arrive as "Already in CRM" unless the client chooses to call recent ones. Title, company, job title, source, amount, city, status/stage and any extra fields (custom `UF_CRM_BUDGET` → `{{budget}}`) become `{{variables}}`. After each call (each step once, even when retried):
  - the lead status or deal stage is set from the outcome, and captured details go to the lead/deal fields the client mapped (custom fields too);
  - a **timeline comment** with the outcome, summary, call-back time and captured details;
  - the call is added to Bitrix24's **call log** on the record (`telephony.externalcall.register/finish`: direction, duration, answered / no answer / busy) with the **transcript** attached; a deal's call goes on its contact;
  - a follow-up **to-do** (`crm.activity.todo.add`) for the record's responsible person or a chosen user, due the next working morning (default: interested and call-back);
  - optionally a **deal** in a chosen pipeline and stage for an interested lead that has none;
  - inbound callers and leads added in VoicePilot are matched to a Bitrix24 lead or contact by phone or email (`crm.duplicate.findbycomm`), or added as a new lead after an answered call (client can turn this off).

  Imports run every `SYNC_INTERVAL_SECS` and on "Sync now". For **instant import**, the client also creates an **outbound webhook** in Bitrix24 pointing at the handler URL shown in Settings (`/api/integrations/bitrix24/event/<id>`, events ONCRMLEADADD/UPDATE or ONCRMDEALADD/UPDATE) and pastes its application token; requests without that token are refused, and the import runs ~20 s later. Each lead links to its Bitrix24 page. If the webhook is deleted or loses its permissions, the card asks for a new URL (settings are kept). Bitrix24 allows about 2 requests a second per portal; VoicePilot waits and retries when told to slow down. REST webhooks need a Bitrix24 plan that includes them, and the webhook acts as the user who created it (it sees only what that user can see).
- **Google Sheets**: one tab of a spreadsheet is the lead list (phone column required; other columns become `{{variables}}`). Rows already there are "existing" unless the client chooses to call them; rows added later are new. After each call, "Call status", "Call summary" and "Last called" columns are filled in.
- **Google Calendar**: agents get `check_availability` and `book_appointment` tools on calls (and in the chat test), within the client's booking hours (India time). Bookings are created in the chosen calendar with the caller's name and phone.
- **Calendly**: the same two tools, against one Calendly event type the client picks. Free times, buffers and limits come from Calendly; the booking is made through Calendly's Scheduling API, which emails the caller the invite, so the agent uses the lead's email or asks for it. The meeting location is taken from the event type ("you call them" uses the caller's number). Event types that take payment or have required questions the agent can't answer can't be chosen. If an agent may book with both calendars, it uses Calendly.
- **Slack** (group "Team chat"): the client adds VoicePilot to its Slack workspace and picks a channel. Every answered **phone** call (browser and chat tests never) is posted there: outcome, caller, agent, duration, campaign, call-back time, the AI summary and captured details, with buttons **Call back now** (same agent and number), **Do not call** (with a confirmation) and **Open in VoicePilot** (opens the call at `#/calls/<id>`). The client chooses:
  - which outcomes, directions and agents are posted, and unanswered calls never / only when a campaign gives up (and manual calls) / every try;
  - a different channel per outcome (e.g. interested → #hot-leads);
  - **hot outcomes** (default interested and call-back) that @mention people, user groups, @here or @channel, and are sent as direct messages to chosen people with a link to the channel post;
  - the transcript in the message's thread, captured details, buttons, and masked phone numbers;
  - **campaign updates** (started, paused with the reason, finished with the numbers), **alerts** when another integration needs reconnecting or write-backs keep failing (at most one per integration every 6 h), and a **daily summary** at a time of day (India time) in a chosen channel;
  - the **`/voicepilot`** command: `stats [today|week|month]`, `lead <phone or name>`, `campaigns`, `help` (answers only the person who asked), and, if turned on with an agent and number, `call <phone> [name]` and a **Call now** button on lead lookups (new numbers are added as leads).

  Posts are queued like write-backs (Activity shows them) and sent within ~20 s; a retry never posts the summary twice. A channel that disappears, is archived or is private without VoicePilot shows on the card. Removing the app in Slack marks the card "Needs attention".
- **Always-on campaigns** ("Keep running: call new leads as they arrive") call new CRM / sheet leads within minutes, inside calling hours.

Write-backs are queued in the database (`SyncJob`) and retried; each integration's **Activity** shows them. Tokens are encrypted like phone credentials and never sent to the browser. Disconnecting revokes access; imported leads stay.

Google caveat: while the OAuth consent screen is in **Testing**, only listed test users can connect and Google expires their access after 7 days (the card then shows "Connect again"). Sheets and Calendar scopes are "sensitive": publishing the app for everyone needs Google's verification.

HubSpot also connects **without the OAuth app**: on the HubSpot card a client can choose "Use a private app access token", create a private app in their own HubSpot account (Settings → Integrations → Private Apps, or Development → Legacy apps) with the scopes shown, and paste its `pat-…` token. VoicePilot checks the token (account, scopes) before saving it encrypted; it never expires, so nothing is refreshed. Everything works as with the sign-in except instant webhook imports (changes arrive on the next import). If the private app is deleted or its token rotated, the card asks for a new token. Disconnecting can't revoke a private app token: the client deletes the app in HubSpot. This option is HubSpot only, and it works even when `HUBSPOT_CLIENT_ID/SECRET` aren't set.

HubSpot caveats: the app needs `"distribution": "marketplace"` (a private app installs in at most 10 accounts; a marketplace app in 25 until HubSpot lists it, after you "Begin publishing" and sign the Acceptable Use Policy). Its Auth settings must have exactly the scopes listed in `.env.example` as required; HubSpot refuses the sign-in when the app requires a scope VoicePilot doesn't ask for. Calls use HubSpot's dated API (`HUBSPOT_API_VERSION`, default `2026-03`).

Salesforce caveats: create an **External Client App** (Setup → External Client App Manager) with OAuth on, the callback URL below, and the scopes "Manage user data via APIs (api)" and "Perform requests at any time (refresh_token, offline_access)"; leave the extra flows off. PKCE and refresh-token rotation are required by Salesforce and handled here. Put its Consumer Key and Secret in `SALESFORCE_CLIENT_ID/SECRET`. A **Local** app works for your own org; since September 2025 Salesforce blocks users of *other* orgs from connecting an app their admin hasn't installed, so clients need the app distributed to them (Packaged) or approved by their admin. The org needs API access (Enterprise, Unlimited, Developer; Professional only with the API add-on) and the connecting user the "API Enabled" permission. Each import and write-back uses a few of the org's daily API calls. Sandboxes: set `SALESFORCE_LOGIN_URL=https://test.salesforce.com`.

Slack setup: create the app from `deploy/slack-app-manifest.yml` (api.slack.com/apps → Create New App → From an app manifest). It sets the bot scopes (`chat:write`, `chat:write.public`, `channels:read`, `groups:read`, `channels:join`, `im:write`, `users:read`, `usergroups:read`, `commands`), the redirect URL, the `/voicepilot` command, the interactivity URL (`/api/integrations/slack/interactive`) and the events URL (`/api/integrations/slack/events`, events `app_uninstalled` and `tokens_revoked`). Put the Client ID, Client Secret and **Signing Secret** in `SLACK_CLIENT_ID/SECRET` and `SLACK_SIGNING_SECRET`; without the signing secret the card stays "not set up", because buttons and commands couldn't be verified. Slack only calls public https addresses, so buttons, `/voicepilot` and events work on the deployed server, not on localhost. For other companies' workspaces, turn on **Manage Distribution → Public Distribution** (no Slack Marketplace review needed for that). User groups need a paid Slack plan; on a free workspace the settings just don't offer them. Token rotation is supported if you turn it on.

Calendly caveats: the app must have the scopes `users:read`, `event_types:read` and `scheduled_events:write` ticked in Calendly's developer portal. Calendly recommends a separate **Production** app for real customers (a Sandbox app is for development). Calendly limits API bookings per Calendly user: 5 a day on the Free plan, 100 a day on paid plans.

### Custom tools and webhooks (client portal: Integrations → Any other app)

For apps without a card, two more cards connect almost anything. Neither needs keys on the server.

**Custom tools** let agents call the client's own APIs during a call, e.g. an order's status or a booking.
- **What a client sets.**
  - Name, snake_case and unique per client. The built-in names `end_call`, `search_knowledge_base`, `check_availability` and `book_appointment` are taken.
  - A description: the agent reads it to decide when to use the tool.
  - The method and URL.
  - The details the agent collects: name, type (text, number, whole number, yes/no), description, required, allowed values.
  - Headers. **Locked** headers are stored encrypted and never sent back to the browser.
  - A timeout of 1–30 s (default 8), and a sentence to say while the tool runs.
  - On/off, and which agents may use it: all of them, including later ones, or the ones ticked.
  - At most 50 tools per client.
- **Building the request.**
  - The URL can hold `{{detail}}` and the call's variables (`{{phone}}`, `{{name}}`, `{{first_name}}`, `{{email}}`, imported columns, `{{x|fallback}}`). These are URL-encoded.
  - Other details go in a JSON body for POST/PUT/PATCH, otherwise in the query.
  - VoicePilot adds the headers `X-VoicePilot-Call-Id` and `X-VoicePilot-Agent-Id`.
  - Redirects are not followed.
  - A missing required detail is never sent: the agent is told to ask the caller for it.
- **What the agent gets back.**
  - The answer is read up to 256 KB, and the first 4,000 characters go to the agent.
  - On a timeout or an error status, the agent is told the service didn't work, so it can say so.
  - Each use is noted in the call's events.
  - The card shows the last error.
- **Try it** in the tool's editor sends one real request with sample details. Call variables use test values.
- **Moved from the agent page.** Tools used to sit on each agent's Tools tab. That tab is gone, and any tools agents had are moved here automatically at startup (`migrate_agent_tools`). The same tool on several agents becomes one tool for those agents, and header values that look like keys or tokens are encrypted.
- The agents list shows each agent's tools as a badge.
- Integrations is a client page, so an admin manages a client's tools through the API (`/api/clients/<id>/tools`) or the client's login.

**Webhooks: leads in.**
- Each incoming webhook has a private URL, `POST https://<server>/api/hooks/whin_<token>`, for website forms, Zapier, Make, n8n, ad platforms or the client's own software.
  - The token is the only secret. It is stored hashed (for lookup) and encrypted (to show again).
  - "Make a new URL" stops the old one.
  - A `GET` on the URL answers `{"ok": true}`, for apps that check a URL first.
- **What a request can carry.**
  - One lead as a JSON object, a list, or `{"leads": [...]}` with up to 100 leads.
  - Form posts (urlencoded or multipart) also work.
  - At most 1 MB a request, and 120 requests a minute per URL.
- **How fields are read.**
  - A phone number is required. Indian numbers can leave out +91.
  - The name, first and last name, and email are also read.
  - Common field names are recognised (`mobile`, `phone_number`, `full_name`, `email_address`, …). For anything else, the client sets **Field matching**, with dotted paths for nested JSON (`contact.phone`).
  - Up to 40 other values become lead fields and `{{variables}}`.
- **New and known numbers.**
  - A number that is already a lead is updated (its status and call history are kept) or skipped, as the client chooses.
  - New leads get source `webhook`, so always-on campaigns call them.
- **The answer.**
  - `200` with `{ok, received, created, updated, skipped, leads}`.
  - Errors: `404` unknown URL, `403` turned off, `413` too big, `422` unreadable body or no phone, `429` too many requests.
- The editor shows the last 20 requests and the last body, and suggests field paths from it.

**Webhooks: events out.**
- VoicePilot sends what happens to the client's https URL.
- **Events.**
  - `call.completed`: an answered call, with summary, outcome, captured details and, optionally, the transcript.
  - `call.missed`: no answer, busy, failed, or nobody spoke. It carries a reason and whether it is final.
  - `appointment.booked`
  - `campaign.started`, `campaign.paused`, `campaign.completed`
  - Only calls on phone numbers send events; browser and chat tests don't.
  - Each webhook can be limited to some agents. Campaign events follow the campaign's agent.
- **Body.** `{"id": "evt_…", "type": "call.completed", "created_at": "…", "test": false, "data": {"call": {…, "agent": {…}, "url": "<link to the call>"}, "lead": {…}, "campaign": {…}}}`.
- **Headers.** `X-VoicePilot-Event`, `X-VoicePilot-Event-Id`, `X-VoicePilot-Delivery`, `X-VoicePilot-Timestamp`, the client's own headers (locked values encrypted), and `X-VoicePilot-Signature: t=<unix time>,v1=<hex>`.
- **Checking the signature.**
  - `v1` is the HMAC-SHA256 of `<t>.<raw body>` with the webhook's signing secret (`whsec_…`).
  - It is shown when the webhook is created, can be shown again, and can be rotated. The editor has Node and Python snippets that check it.
  - Refuse timestamps older than 5 minutes.
- **Delivery.**
  - Each event is queued in the database (`WebhookDelivery`) and sent within seconds by a background worker, 8 at a time, with a 10-second timeout. Any 2xx counts as delivered.
  - Timeouts, network errors, 408/425/429 and 5xx are retried after 1 min, 5 min, 30 min, 2 h and 6 h, then marked failed.
  - Other 4xx answers and redirects fail at once.
  - An event is never queued twice for the same webhook and call. A retry after a timeout can still arrive twice, so receivers should skip an `id` they have seen.
- **The editor** sends a test event (marked `"test": true`, never retried) and lists the last 50 deliveries, each with its payload, the server's answer and a **Resend** button. Deliveries are kept 30 days.
- URLs must be https and public. Plain http and private addresses are allowed only with `ALLOW_PRIVATE_TOOL_URLS=true`, for local development.

## 2. Credit guards (you have limited free credits)

| Guard | Default | Where |
|---|---|---|
| Hard max call length (all calls) | 300 s | `MAX_CALL_SECONDS_CAP` in `.env` |
| Per-agent max call length | 180 s | agent form |
| Voice AI cost cap per call (phone line not included) | ₹10 | `MAX_COST_PER_CALL_INR` in `.env` |
| Silence → "Are you still there?" → hang up | 12 s | agent form |
| Bad key / no credits → call ends with an error (no silent retry loop) | — | `app/voice/bot.py` |

Every call's cost is calculated from the rates in `.env` (Settings → Cost rates shows the active values). Defaults are Sarvam's pay-as-you-go prices as billed in Nov 2026: voice ₹2 per 1,000 characters, speech recognition ₹0.49 per minute of caller speech, AI model ₹10 / ₹0.25 cached / ₹25 per 1M tokens. Phone calls add the line rate (`PRICE_EXOTEL_PER_MIN`, default ₹1/min in 60 s pulses; set yours from your Exotel invoice).
Voice output is ~95% of the voice AI cost, so typical cost is about ₹2.8/min plus the phone line. Compare a day's total with the Sarvam dashboard's usage breakdown to confirm.

## 3. Full test (no telephony account needed)

### 3a. Automated end-to-end test (about ₹2–3 of Sarvam credits)

With the backend running and `SARVAM_API_KEY` in `.env`:

```bash
cd backend
uv run python scripts/e2e_test.py
```

The script plays the caller. It generates three caller lines with Sarvam TTS and talks to a real agent twice:

1. **Browser call** over WebRTC (the same path as the UI's "Start browser call").
2. **Phone call** over the telephony WebSocket in Exotel's 8 kHz wire format. The script acts as the phone provider, so this tests the exact code path a real phone call uses, with no Twilio/Exotel account.

It also runs a 2-turn **text chat**. The client it creates gets a custom tool (`check_order_status`, served by a mock inside the script on localhost, so start the backend with `ALLOW_PRIVATE_TOOL_URLS=true` for this test), and the agent has `end_call`.

It prints per-turn latency, both server-measured and as heard by the caller (which includes Sarvam's end-of-speech wait), plus the transcript and cost. It finishes with PASS/FAIL checks:

- client + agent created together
- text chat replies
- greeting heard
- ≥2 turns measured
- tool called with the right order number
- agent hung up via `end_call`
- call saved without error

The test client stays in the UI so you can inspect it. Add `--cleanup` to delete it, or `--skip-chat` / `--skip-browser` / `--skip-phone` to run parts.

### 3b. Manual checklist (your own voice, ~₹10)

| # | Test | How | Expect |
|---|---|---|---|
| 1 | Create | New client with your own prompt | Agent appears under the client, v1 |
| 2 | Prompt | Text chat tab: ask in-scope and out-of-scope questions | Follows instructions and guardrails |
| 3 | Greeting + basic call | Start browser call, ask 2–3 questions | Greeting plays at once; replies mostly green (< 1 s) |
| 4 | Barge-in | Talk over the agent mid-sentence | Agent stops and listens |
| 5 | Language | Turn on *Follow the caller's language*; speak Hindi, then ask "talk in English", then complain "you're still speaking Hindi" | Reply and voice switch on that turn; the complaint keeps English; the call log notes each switch |
| 6 | Silence | Stay silent | "Are you still there?" after the idle timeout, then goodbye + hang-up |
| 7 | Tools | Add an HTTP tool pointing at any API you have | Agent calls it and speaks the result |
| 8 | End call | Say "that's all, bye" | Goodbye message, call ends by itself |
| 9 | Limits | Set max call length to 30 s | Call ends at 30 s |
| 10 | Versioning | Edit the prompt, save, call again | Version bumps; Call history shows the new version |
| 11 | History | Open a call in Call history | Transcript, latency avg/p95, cost |
| 12 | Mobile | `npm run build`, `ngrok http 7860`, open the ngrok URL on your phone (mobile data) | Works on a real mobile network |

After the first calls, compare the app's cost estimate with the drop in your Sarvam credit balance.

## 4. Real phone calls

The phone provider must reach your backend over the internet, so expose port 7860 with ngrok:

```bash
ngrok http 7860
# put the https URL in .env:  PUBLIC_BASE_URL=https://xxxx.ngrok-free.app
# restart the backend
```

Running the built UI on :7860 (see above) also makes the app itself reachable at the ngrok URL.

### Twilio (fastest to start: trial account, ~$15 credit)

1. Sign up at twilio.com, get a phone number, and **verify your own mobile number** (trial accounts can only call verified numbers; calls are capped at 10 min).
2. Console → Voice → **Geographic permissions**: enable **India** (or your country).
3. `.env`: `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER` (E.164, e.g. `+1415…`).
4. **Outbound:** Test lab → Phone call → Twilio → your mobile number → **Call this number**.
5. **Inbound:** in Twilio, set the number's *A call comes in* webhook to
   `POST https://xxxx.ngrok-free.app/telephony/twilio/incoming`, then click **Use this agent for inbound calls** on the agent you want.

Trial accounts play a short Twilio notice before connecting.

### Exotel (Indian numbers; needs KYC)

1. Exotel account + KYC + an ExoPhone. Ask Exotel support to **enable voice streaming (Voicebot applet)** if you don't see it.
2. App Bazaar: create a flow **Call Start → Voicebot → Hangup**, and set the Voicebot URL to
   `wss://xxxx.ngrok-free.app/ws/telephony`. Note the flow's **App ID**.
3. `.env`: `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN`, `EXOTEL_ACCOUNT_SID`, `EXOTEL_SUBDOMAIN` (`api.exotel.com`, or `api.in.exotel.com` for Mumbai accounts), `EXOTEL_CALLER_ID` (your ExoPhone), `EXOTEL_FLOW_APP_ID`.
4. **Outbound:** Test lab → Phone call → Exotel. The backend matches the incoming stream to the agent that dialed it.
5. **Inbound:** point your ExoPhone at the same flow, and click **Use this agent for inbound calls**.

### Clients' own numbers (Exotel or Plivo)

The setup above is the **workspace number**, shared by every client. A client that already has an Exotel or Plivo account can use its own number instead: **Clients → Phone numbers → Add number**. Their API credentials are stored encrypted (`CREDENTIALS_KEY`), calls are billed to their account, and each number picks the agent that answers it. In an agent's Phone playground, **Call from** lists the client's numbers.

- **Exotel:** enter the ExoPhone, account SID, region, API key/token and the flow's App ID. After saving, copy the number's own **Voicebot applet URL** (`wss://…/ws/telephony/line/<id>`) into the client's flow and attach the flow to the ExoPhone. Exotel has no API for this step.
- **Plivo:** enter the number (with country code), Auth ID and Auth Token. Saving creates an application in the client's Plivo account and links the number to it, so inbound calls reach the agent with no manual setup. Removing the number gives back the application it had before.

**Check** re-tests the credentials (and re-connects a Plivo number). `PUBLIC_BASE_URL` must be https.

> Sarvam's own ₹59/month numbers only work with Sarvam's managed Voice Agents, so they can't be connected to this app.

## 5. What the latency numbers mean

Each turn is measured on the server from **Sarvam's end-of-speech signal** to **the first agent audio sent**:

- **STT**: final transcript ready
- **LLM 1st text**: first token from the LLM
- **TTS 1st audio**: first synthesized audio
- **Total**: agent starts speaking (green < 1 s, amber < 1.5 s, red above)

Not included: the pause before the turn is declared over, and the network/phone leg back to the caller (typically +100–300 ms on phone calls).
The **You heard** column in the browser call measures the full wait in your browser: your mic goes quiet → agent audio starts. That is the number to optimize.

### Making replies faster (agent form → "Response speed & recognition")

| Setting | Caller waits (measured, phone path) | Notes |
|---|---|---|
| Turn detection **Sarvam VAD** (default) | ~2.3–2.6 s | Sarvam's server decides you stopped; most robust on noisy lines |
| Turn detection **Fast (local VAD)**, pause 300 ms | **~1.2–1.4 s** | Our server decides after a 300 ms pause and tells Sarvam to finalize at once; first words kept via a 1 s pre-roll |

- Lower pause = faster, but slow speakers who pause mid-sentence may get cut off (their words still reach the agent as one turn more often than not).
- **Important words** (names, brands, product terms) improve speech recognition of those words.
- Compare settings yourself: `uv run python scripts/e2e_test.py --compare` (3 phone-path calls, about ₹2–2.5).
Each call's avg / p50 / p95 / max latency, transcript, token/char/second usage and cost are saved in **Call history**.

## 6. Agent configuration

| Setting | Effect |
|---|---|
| Greeting | Spoken immediately on connect (no LLM wait) |
| Prompt / instructions | System prompt. Voice rules are appended automatically (short replies, no markdown, language rule, end-call rule) |
| Language / follow the caller | Primary language, and whether the agent follows the caller into other languages (see below) |
| Voice / pace | Bulbul v4 Flash persona (222 voices, filtered by language) |
| Temperature | Lower = more predictable |
| Tools | `end_call` (agent can hang up), the knowledge base and calendar booking when set up, and the client's **custom tools** (Integrations → Custom tools, each with the agents that may use it). The agent calls them mid-conversation and speaks the result |
| Limits | Max call length, silence nudge timeout, goodbye message |

Saving an agent bumps its version. Each call records which version it used.

### Following the caller's language

With **Follow the caller's language** on (Voice tab), the agent can reply in any language both of its speech providers support. **Switch language** sets when it changes:

- **When they speak or ask** (default): it replies in the language the caller is speaking, and switches at once when they ask for one. A short reply ("ok", "haan", a number) or a few English words inside a sentence don't switch it.
- **Only when they ask**: it stays in the language it is speaking until the caller asks for another one, or says they can't understand.

**The AI model decides the language; code makes sure the voice matches** (`app/voice/language.py`, `app/voice/language_follow.py`). Only the model can tell what the caller meant. Speech recognition sometimes writes English in an Indian script ("కెన్ యు చేంజ్ టు ఇంగ్లీష్?" is "can you change to English?"), and "you are not changing to English" is a complaint, not a request for the language just named. Code that read letters and keywords got both wrong on real calls in December 2026.

- **The tag.** The model starts every reply with the language's name, `<Telugu>`. The step between the model and the voice reads it, switches the voice (and Navana's speech model) before the reply is spoken, and strips it. The tag is never spoken, shown or stored.
- **The script wins.** If the reply is written in another script than its tag names, the voice follows the words. A tag naming a language the agent doesn't have is ignored.
- **Tagged history.** Each request shows the model its earlier replies tagged with the language they are written in, worked out from their text, so the start of the prompt is the same every turn and prompt caching keeps working. Without this the model stops tagging.
- **Asking again.** When following the caller, if a reply is tagged with the language the caller is writing in but its text is in another one ("<English>" and then Tamil, to an English caller), the request is made once more with a one-line correction. Nothing of the first reply is spoken; that turn takes about a second longer. It happened on about one turn in twenty in the test replays.
- **Speech recognition.** While following, Sarvam's speech recognition runs in `codemix` mode, which keeps English words in English letters inside Indian-language speech. Set `SARVAM_STT_FOLLOW_MODE=transcribe` in `.env` to go back to the old mode.
- **Phone numbers.** The model writes phone numbers in digits. The voice reads them one digit at a time in the reply's language ("తొమ్మిది ఒకటి, …" in Telugu), so a number is never read as an amount and no digit is lost by the model spelling it out.

| Voice provider | On a switch |
|---|---|
| Sarvam | Same connection, new language and speaker (the same persona where it exists in that language) |
| Navana | Same voice: every Navana voice speaks every language. Speech recognition moves to that language's model (Hindi uses the Hinglish model; English keeps the current one) |
| Gnani | v3 voices speak every language; v2.5 voices switch to one for that language |
| Plivo | A voice for that language |

*Voice in other languages* (Voice tab) sets the voice per language; *Automatic* picks the same speaker if the provider has them in that language, else one of the same gender. The goodbye, silence and retry messages are translated in the background the first time the call switches language. The call log notes each switch ("Language switched to Telugu.") and the language of each line.

Tests: `cd backend && .venv/bin/python -m unittest discover -s tests -t .` (no credits).

Live check: `.venv/bin/python scripts/language_check.py --llm` replays 44 caller turns through Sarvam's AI model exactly as a call runs them: the two real calls of 18 December 2026, an earlier one, and wordings the prompt has never seen. It scores whether each reply is tagged, in an acceptable language and in one language only, and costs about ₹0.10 a run. `--only NAME` runs one scenario. `--sarvam` and `--navana` check the voices switching mid-stream.

Last results (December 2026, Sarvam `sarvam-105b`): 40–41 of 44 turns in the right language, every reply tagged, every reply in one language. The misses are the model's own judgement on the hardest lines of the hotel call: a garbled code-mixed line answered in Malayalam, and a Tamil sentence answered in Telugu.

## 7. Deploying to a VPS (Hostinger, Docker)

See **[docs/deploy-vps.md](docs/deploy-vps.md)**: frontend and backend ship in **one container** (`Dockerfile` + `docker-compose.yml`), behind the server's Nginx at https://voicepilot.n3xglobalsolutions.com. In short: add the Cloudflare DNS record, fill in `.env`, run `docker compose up -d --build`, then add the Nginx site and certificate.

Updating: `git pull && docker compose up -d --build`. New tables and columns are added on startup (the SQLite database in the `app-data` volume is kept), and clients without a portal login get one (see *Admin and client logins*). The container log lists each login created.

## 8. Deploying later (AWS)

See Part C of [docs/research-and-costs.md](docs/research-and-costs.md) and [docs/deployment-and-scaling.md](docs/deployment-and-scaling.md). The API endpoints can move to Lambda. Live calls need a long-running container (ECS Fargate) because calls are persistent WebSocket/WebRTC streams.
