# WhatsApp follow-ups: Meta's per-user limit on marketing messages

**Status:** partly fixed. Delivery reports (P1) and the 24-hour wait before Resend (part of P2) are built; the rest is still open (see [What's built](#whats-built-so-far))
**Area:** WhatsApp follow-ups after campaign calls ([backend/app/integrations/whatsapp.py](../backend/app/integrations/whatsapp.py))
**Checked against Meta's documentation:** 16 Dec 2026

---

## Summary

WhatsApp limits how many **marketing** template messages one person can receive **from all businesses combined**. People who get a lot of marketing messages and rarely read them are the first to hit this limit. When that happens, Meta accepts our send request but **does not deliver the message**. The failure (error **131049**) is reported later, through a webhook.

VoicePilot doesn't listen to that webhook. So the message stays **"Sent"** (green) in the WhatsApp log and in the campaign counts, even though the lead never got it. Clients see follow-ups reported as sent that never arrived, and we can't tell them how many.

The limit itself can't be avoided or switched off. What we can fix:

1. Learn what was actually delivered.
2. Handle 131049 the way Meta asks: wait at least 24 hours before trying again.
3. Avoid sends we know will be blocked.
4. Report the real numbers to the client.

### What's built so far

Built on 16 Dec 2026:

- **Delivery reports.** VoicePilot now listens to Meta's webhook (P1). Messages show as Delivered, Read or Held back, and the campaign counts include how many were delivered.
- **Readable errors.** 131049, 131050 and 130472 now show plain-language messages.
- **Resend gate.** Resend is refused for 24 hours after a 131049 hold, and always after 131050 (the person opted out).

Still open:

- An automatic retry after 24 hours.
- A US-number filter.
- A warning when a Marketing template is chosen.
- A per-lead cool-down across a client's campaigns.
- A clearer message after a test send.

---

## 1. What Meta does

From Meta's page on per-user marketing limits ([source](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/marketing-templates/per-user-limits/)):

| | |
|---|---|
| **The rule** | "WhatsApp may limit the number of marketing template messages a WhatsApp user receives from any business in a given period of time when they are less likely to be receptive and engage with those messages." |
| **Per person, not per business** | The count covers messages from **every** business, so a lead can be capped before we have ever messaged them. |
| **Who gets capped** | Decided from "a dynamic view of an individual's recent marketing message read rate and how many messages they currently have in their inbox from friends, family, and businesses." It changes over time with the person's engagement. |
| **How many messages** | Meta doesn't publish a number. A business can't look up a person's remaining allowance before sending. |
| **Which templates** | Templates in the **Marketing** category. The rule does not cover Utility or Authentication templates. |
| **Exception** | "If a WhatsApp user responds to a marketing message, it starts a 24-hour customer service window. Marketing messages sent within this window do not count towards the limit." |
| **How a block is reported** | The send request itself succeeds and returns a message id (`wamid`). Later, "the messages webhook is triggered with status set to `failed` and error code set to `131049`." |
| **Retrying** | "Wait at least 24 hours before attempting to resend." If you try again sooner, you get more 131049 errors, and "further delivery attempts to these users may be unavailable for up to 24 hours." Sends to other people are not affected. |
| **US numbers** | "WhatsApp does not currently deliver marketing template messages to WhatsApp users with United States phone numbers (numbers composed of a +1 dialing code and a US area code)." This pause started on 1 April 2025 and has no announced end date. |

Related, but a different cause: **131050** means the person has chosen to stop receiving marketing messages from this business. It is an opt-out, not the engagement limit, so it should not be retried on a timer. (This comes from third-party error lists; Meta's per-user page doesn't mention it.)

Meta's page doesn't say whether a held-back message is billed. Confirm this on a client's billing in WhatsApp Manager before telling clients either way.

---

## 2. Why it hits our follow-ups in particular

- **Our leads are the people this limit targets.** Leads for outbound campaigns often get many promotional WhatsApp messages from many businesses, and read few of them. That low read rate is exactly what Meta uses to decide who gets capped.
- **Most follow-up templates are Marketing.** A message such as "we tried to call you about…", or an offer after an "interested" call, is promotional, so Meta reviews it as a Marketing template.
- **"Not answered" messages have no open window.** A lead who didn't pick up hasn't replied to anything, so no 24-hour customer service window is open, and the message counts toward the limit.
- **Our own volume adds up.** A lead can get one message per trigger per campaign ([whatsapp.py:366](../backend/app/integrations/whatsapp.py#L366)). In practice that is often two: "not answered" after the first missed call, then an outcome message after a later call. A lead in several campaigns of the same client gets messages from each one. Every unread message lowers the lead's engagement further.

---

## 3. How it shows up in VoicePilot today

| Where | What happens now | Effect |
|---|---|---|
| Sending: `send()` ([whatsapp.py:485](../backend/app/integrations/whatsapp.py#L485)) | A message is marked `sent` as soon as Meta returns a `wamid`. We don't subscribe to Meta's webhooks ([whatsapp.py:18](../backend/app/integrations/whatsapp.py#L18)), so a later 131049 never reaches us. | The log shows a green **Sent** for messages that were never delivered. |
| Campaign stats ([api/campaigns.py](../backend/app/api/campaigns.py), `whatsapp_stats`) | Counts only `pending`, `sent` and `failed`. | Reported reach is too high, by an unknown amount. |
| Test send ([TemplateModal.tsx:181](../frontend/src/features/whatsapp/TemplateModal.tsx#L181)) | Says "Meta accepted it… It should arrive in a few seconds." | If the tester's own number is capped, nothing arrives and it looks like our bug. |
| Resend button ([api/whatsapp.py:204](../backend/app/api/whatsapp.py#L204)) | Works only on `failed` messages. | Held-back messages show as `sent`, so they can't be resent. Once we mark them failed, Resend would allow an immediate retry, which Meta says to avoid. |
| Retry schedule ([whatsapp.py:75](../backend/app/integrations/whatsapp.py#L75)) | 1 min, 5 min, 30 min, 2 h. | Too short for 131049. Adding 131049 to `RETRY_CODES` as-is would only produce more 131049 errors. |
| Error text (`FRIENDLY`, [whatsapp.py:60](../backend/app/integrations/whatsapp.py#L60)) | No entry for 131049 or 131050. | If we ever receive one, the client sees Meta's raw text. |
| Choosing a template for a campaign ([WhatsAppFollowUps.tsx](../frontend/src/features/campaigns/WhatsAppFollowUps.tsx)) | No warning when a Marketing template is chosen, and no check for US numbers. | Clients can't see the risk when they set up a campaign. |
| Duplicate check ([whatsapp.py:366](../backend/app/integrations/whatsapp.py#L366)) | Checks per campaign, lead and trigger only. | Nothing caps how many marketing messages one lead gets from one client across campaigns. |

The result for a client: "120 sent" in the campaign might mean 120 delivered, or 70. Neither they nor we can tell.

---

## 4. What we can't change

- We can't see in advance who is capped, raise the limit or ask for an exemption.
- **Changing the category to Utility is not a fix.** Meta reviews each template's category and can re-categorize one, and misusing categories puts the template and the account's quality at risk. Use a Utility template only when the message really is utility. One example is confirming a callback time the lead asked for.
- Marketing templates to US numbers won't be delivered outside an open customer service window, whatever we do.

---

## 5. Proposed fixes, in order

### P1: Learn what was actually delivered (Meta webhook): built

**How it works now**

- The webhook endpoint is `/api/integrations/whatsapp/webhook`, in [api/whatsapp.py](../backend/app/api/whatsapp.py). It is public, like the HubSpot and Slack webhooks.
- The processing is `handle_webhook()` in [integrations/whatsapp.py](../backend/app/integrations/whatsapp.py).
- The verify token is generated by VoicePilot (one per workspace, derived from the credentials key) and shown in **WhatsApp → Connection**.
- Each event must be signed with the **App secret** of the connected account it is for. An event that isn't signed correctly gets a 401, and nothing is recorded.
- When the App secret is saved, VoicePilot checks it against the access token (`appsecret_proof`) and subscribes the app to the WhatsApp Business Account (`POST /{waba_id}/subscribed_apps`).
- Tests: [tests/test_whatsapp_webhook.py](../backend/tests/test_whatsapp_webhook.py).

**Setup for a client whose Meta app's webhook is already used by another system**

1. Create a second Meta app in the same business. A new phone number is not needed: the number belongs to the WhatsApp Business Account, not to the app.
2. Give a system user that app plus the WhatsApp account. Generate a never-expiring token for that app with `whatsapp_business_messaging` and `whatsapp_business_management`.
3. In VoicePilot, open **WhatsApp → Connection** and paste the token.
4. In the new app, open **WhatsApp → Configuration → Webhook**. Paste the **Callback URL** and **Verify token** shown in VoicePilot, click **Verify and save**, then subscribe to the `messages` field.
5. Paste the new app's **App secret** (App settings → Basic) in VoicePilot's Connection and save.
6. Switch the app to **Live**. In Development mode, Meta sends only test events.

Both apps receive every event for the WhatsApp account. VoicePilot ignores message IDs it didn't send, and the other system should do the same.

**Original plan (for reference)**

1. Add a public webhook endpoint, for example `GET`/`POST /api/integrations/whatsapp/webhook`:
   - **GET:** Meta's verification check. Compare `hub.verify_token` with our token and echo `hub.challenge`.
   - **POST:** check `X-Hub-Signature-256` (an HMAC-SHA256 of the raw body, keyed with the Meta app secret) before trusting anything.
2. For each `entry[].changes[].value.statuses[]`, find the `WhatsAppMessage` whose `wa_message_id` matches `id`. Record `delivered`, `read` or `failed`, with the time, plus the error `code` and `title` from `errors[]`.
3. Add new fields to `WhatsAppMessage`:
   - an `error_code` column
   - `delivered_at` and `read_at` columns
   - the status values `delivered` and `read`, so the status runs `pending → sent (accepted) → delivered → read`, or `→ failed`.
4. Match each event to the right client through `metadata.phone_number_id` (or the WABA id in `entry[].id`).

**Setup complication.** Each client connects its own WhatsApp Business Account with its own token. Meta configures webhooks per **Meta app**, and each WABA has to be subscribed to that app (`POST /{waba_id}/subscribed_apps`). There are two ways to do this:

- **Quick:** each client pastes our webhook URL and a verify token into their Meta app. They also give us the app secret, stored encrypted next to the token, so we can check signatures. The WhatsApp connect form gains two fields.
- **Long term:** become a Meta **Tech Provider**, with one app and Embedded Signup. Clients connect with a login instead of pasting ids, and one webhook serves every client.

### P2: Handle 131049 the way Meta asks

*Built: the friendly messages and the 24-hour Resend gate (`resend_blocked()`). Not built: the automatic retry.*

- Add a plain-language message to `FRIENDLY`, for example: *"WhatsApp held this back: the person gets a lot of marketing messages and hasn't been reading them. It wasn't delivered. We'll try once more tomorrow."*
- Retry **automatically once, no sooner than 24 hours** later (25 h gives a margin). If that is also blocked, mark the message failed for good. Keep this separate from `RETRY_CODES` and `RETRY_DELAYS`.
- Disable the **Resend** button until 24 hours after the block, with a note explaining why.
- **131050 (opted out):** never retry. Show it on the lead, and don't queue marketing templates to that lead again.

### P3: Avoid sends we know will fail

- **US numbers:** don't queue Marketing templates to numbers with +1 and a US area code. Log the message as skipped, with the reason. Canada also uses +1, so check the region with a phone-number library rather than the prefix.
- **Show the category when choosing a template** for each trigger, and warn on Marketing: *"WhatsApp may not deliver this to people who get many marketing messages."*
- **Per-lead cool-down across a client's campaigns:** at most one Marketing template per lead every N days (a client setting, default 7). This cuts our own share of the lead's unread messages.
- **Encourage replies.** A quick-reply button ("Call me back", "Not interested") gets a reply, which opens a 24-hour window. Marketing messages inside that window don't count toward the limit, and we also learn the lead's intent.

### P4: Show the real numbers

- Campaign detail and the WhatsApp page show **Accepted / Delivered / Read / Held back by WhatsApp / Failed** instead of only Sent and Failed.
- Change the test-send text to "Meta accepted it. Delivery is confirmed when WhatsApp reports it." It should update when the delivery status arrives.
- Later, possibly: send an SMS instead when a "not answered" message is held back. SMS isn't integrated yet.

---

## 6. What to tell clients until P1 ships

- **"Sent" in VoicePilot means Meta accepted the message, not that it was delivered.**
- Real delivery numbers are in **WhatsApp Manager → Insights** and in each template's insights (sent, delivered, read).
- Expect some leads, especially ones who get a lot of promotional WhatsApp messages, not to receive marketing follow-ups. WhatsApp doesn't publish how many.
- Use a Utility template only when the message really is utility, for example a callback confirmation. Use Marketing for anything promotional.
- Don't press Resend repeatedly on the same lead. Wait at least a day.

---

## 7. Open questions

1. **Webhook setup:** each client configures its own Meta app for now (P1). Should we move to Tech Provider and Embedded Signup later?
2. **Cool-down:** what default N days for one Marketing template per lead, and should clients be able to turn it off?
3. **SMS fallback:** should a "not answered" message that WhatsApp held back fall back to SMS?
4. **Billing:** are held-back messages charged? Check one client's billing before telling clients.
5. **US pause:** Meta's page says "currently". Check again before building the US filter.

---

## Sources

- Meta, per-user marketing template limits: https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/marketing-templates/per-user-limits/
- Braze, Meta resources (US marketing pause, error 131049): https://braze.com/docs/user_guide/message_building_by_channel/whatsapp/meta_resources
- Zoho, pause on WhatsApp marketing messages for US numbers: https://help.zoho.com/portal/en/kb/marketing-automation-2-0/faqs/marketing-campaigns/whatsapp/articles/what-is-the-pause-on-whatsapp-marketing-messages-for-us-numbers
- WATI, error 131049 explained: https://www.wati.io/en/blog/whatsapp-error-131049/
- Dotdigital, WhatsApp troubleshooting (131050): https://marketing.help.dotdigital.com/en/articles/11316018-whatsapp-messaging-troubleshooting
