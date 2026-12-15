"""Voicemail and network messages on outbound calls: the phrases, the pipeline step that hangs up,
and what such a call does to its lead and campaign entry (not answered: retried, never do-not-call).
No network: the after-call analysis's AI model is stubbed.

Run from backend/:  .venv/bin/python -m unittest discover -s tests -t .
"""

import json
import unittest
from unittest import mock

from pipecat.frames.frames import TranscriptionFrame
from pipecat.tests.utils import run_test
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.agents.models import AgentConfig
from app.core.db import Agent, CallSession, Campaign, CampaignEntry, Client, Lead
from app.outreach import analysis
from app.outreach.leads import VOICEMAIL, count_as_voicemail, on_call_ended
from app.voice.voicemail import VoicemailDetector, voicemail_phrase


def said(text: str) -> TranscriptionFrame:
    return TranscriptionFrame(text=text, user_id="caller", timestamp="")


class Phrases(unittest.TestCase):
    def test_voicemail_and_network_messages_match(self):
        for text in (
            "The person you are calling is not available. Please leave a message after the tone.",
            "When you have finished recording, you may hang up or press 1 for more options.",
            "Sorry, I can’t take your call right now.",  # a curly apostrophe
            "The number you have dialled is currently switched off. Please try again later.",
            "The subscriber you are trying to reach is not reachable.",
            "Your call has been forwarded to an automated voice messaging system.",
            "Welcome to ABC Motors. Press 1 for sales, press 2 for service.",
            "आप जिस नंबर पर कॉल कर रहे हैं वह अभी स्विच ऑफ है।",
            "कृपया बीप के बाद अपना संदेश छोड़ें",
            "நீங்கள் அழைக்கும் எண் தற்போது ஸ்விட்ச் ஆஃப் செய்யப்பட்டுள்ளது",
        ):
            with self.subTest(text=text):
                self.assertIsNotNone(voicemail_phrase(text))

    def test_people_answering_do_not_match(self):
        for text in (
            "Hello?",
            "Hello, who is this?",
            "Yes, tell me.",
            "I'm busy right now, call me later.",
            "He is not available right now.",
            "Hello, you have reached Nuke PC, how can I help you?",  # a receptionist
            "Please hang up, I'm not interested.",  # a person's wish: the analysis handles it
            "Say your name and why you're calling.",  # call screening: the greeting answers it
            "हाँ बोलिए, कौन?",
            "ஹலோ, யாரு பேசுறது?",
        ):
            with self.subTest(text=text):
                self.assertIsNone(voicemail_phrase(text))

    def test_extra_phrases(self):
        self.assertIsNone(voicemail_phrase("Jio welcome tune is playing"))
        self.assertEqual(voicemail_phrase("Jio welcome tune is playing", ["Welcome Tune"]), "welcome tune")


class Detector(unittest.IsolatedAsyncioTestCase):
    async def test_hangs_up_once_and_hides_the_recording_from_the_agent(self):
        heard: list[str] = []

        async def on_detected(text: str):
            heard.append(text)

        detector = VoicemailDetector(on_detected)
        down, _ = await run_test(
            detector,
            frames_to_send=[said("Hello"), said("The person you"), said("are calling is not available"), said("Leave a message")],
            expected_down_frames=[TranscriptionFrame, TranscriptionFrame],  # "Hello", "The person you"
        )
        self.assertEqual([f.text for f in down], ["Hello", "The person you"])
        # Split across two recognised segments, still matched; called once, the rest held back.
        self.assertEqual(heard, ["Hello The person you are calling is not available"])

    async def test_a_conversation_passes_through(self):
        async def on_detected(text: str):
            self.fail(f"detected on {text!r}")

        await run_test(
            VoicemailDetector(on_detected),
            frames_to_send=[said("Hello?"), said("Yes, tell me, who is this?")],
            expected_down_frames=[TranscriptionFrame, TranscriptionFrame],
        )

    async def test_only_the_start_of_the_call_counts(self):
        async def on_detected(text: str):
            self.fail(f"detected on {text!r}")

        await run_test(
            VoicemailDetector(on_detected, window_secs=-1),  # the window is already over
            frames_to_send=[said("Please leave a message after the tone")],
            expected_down_frames=[TranscriptionFrame],
        )


class Outcomes(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        SQLModel.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        client = Client(name="Nuke PC")
        agent = Agent(name="Bharathi", client_id=client.id, config=AgentConfig().model_dump())
        self.db.add_all([client, agent])
        self.client_id, self.agent_id = client.id, agent.id

    def tearDown(self):
        self.db.close()

    def campaign_call(self, attempts: int = 1, max_attempts: int = 3, turns: int = 2) -> tuple[CallSession, CampaignEntry, Lead]:
        campaign = Campaign(name="Test", client_id=self.client_id, agent_id=self.agent_id, line_id="line", max_attempts=max_attempts)
        lead = Lead(client_id=self.client_id, phone="+918884856356", status="calling")
        call = CallSession(agent_id=self.agent_id, agent_version=1, channel="plivo", direction="outbound",
                           lead_id=lead.id, campaign_id=campaign.id, status="active", turns=turns)
        entry = CampaignEntry(campaign_id=campaign.id, lead_id=lead.id, status="calling", attempts=attempts, last_call_id=call.id)
        self.db.add_all([campaign, lead, call, entry])
        self.db.commit()
        return call, entry, lead

    def test_heard_on_the_call_counts_as_not_answered_and_is_retried(self):
        call, entry, lead = self.campaign_call()
        count_as_voicemail(self.db, call)
        self.db.commit()
        self.assertEqual(call.status, "no_answer")
        self.assertEqual(call.analysis["outcome"], VOICEMAIL)
        self.assertEqual((entry.status, entry.outcome), ("retry", VOICEMAIL))
        self.assertEqual((lead.status, lead.last_call_id, lead.do_not_call, lead.outcome), ("no_answer", call.id, False, ""))

    def test_last_attempt_is_unreachable(self):
        call, entry, lead = self.campaign_call(attempts=3, max_attempts=3)
        count_as_voicemail(self.db, call)
        self.assertEqual((entry.status, lead.status), ("unreachable", "unreachable"))

    def test_found_by_the_analysis_undoes_answered(self):
        call, entry, lead = self.campaign_call()
        call.status = "completed"
        on_call_ended(self.db, call)
        self.assertEqual((entry.status, lead.status), ("done", "answered"))
        count_as_voicemail(self.db, call)
        self.assertEqual((call.status, entry.status, lead.status), ("no_answer", "retry", "no_answer"))

    def test_manual_call_found_by_the_analysis(self):
        lead = Lead(client_id=self.client_id, phone="+919000000000", status="calling")
        call = CallSession(agent_id=self.agent_id, agent_version=1, channel="plivo", lead_id=lead.id, status="completed", turns=1)
        self.db.add_all([lead, call])
        on_call_ended(self.db, call)
        self.assertEqual(lead.status, "answered")
        count_as_voicemail(self.db, call)
        self.assertEqual(lead.status, "no_answer")

    def test_not_answered_with_agent_turns_is_not_answered(self):
        call, entry, lead = self.campaign_call(turns=3)
        call.status = "no_answer"
        on_call_ended(self.db, call)
        self.assertEqual((entry.status, lead.status), ("retry", "no_answer"))

    async def analyse(self, call: CallSession, reply: dict) -> None:
        call.status = "completed"
        call.transcript = [
            {"role": "agent", "text": "Hi, this is Bharathi from Nuke PC."},
            {"role": "user", "text": "Please leave a message. When you have finished recording, you may hang up."},
        ]
        on_call_ended(self.db, call)
        self.db.commit()
        with (
            mock.patch.object(analysis, "engine", self.engine),
            mock.patch.object(analysis.catalog, "configured", return_value=True),
            mock.patch.object(analysis, "complete", mock.AsyncMock(return_value={})),
            mock.patch.object(analysis, "record_llm_charge"),
            mock.patch.object(analysis, "reply_text", return_value=json.dumps(reply)),
        ):
            await analysis.analyze_call(call.id)
        self.db.expire_all()

    async def test_analysis_voicemail_never_marks_do_not_call(self):
        call, entry, lead = self.campaign_call()
        await self.analyse(call, {"summary": "A voicemail answered.", "outcome": "voicemail", "callback_time": "", "fields": {}})
        call, entry, lead = self.db.get(CallSession, call.id), self.db.get(CampaignEntry, entry.id), self.db.get(Lead, lead.id)
        self.assertEqual((call.status, call.analysis["outcome"]), ("no_answer", VOICEMAIL))
        self.assertEqual((entry.status, entry.outcome), ("retry", VOICEMAIL))
        self.assertEqual((lead.status, lead.do_not_call, lead.outcome), ("no_answer", False, ""))

    async def test_analysis_other_outcomes_unchanged(self):
        call, _, lead = self.campaign_call()
        await self.analyse(call, {"summary": "Asked not to be called.", "outcome": "do_not_call", "callback_time": "", "fields": {}})
        lead = self.db.get(Lead, lead.id)
        self.assertEqual((lead.status, lead.outcome, lead.do_not_call), ("answered", "do_not_call", True))

    def test_analysis_prompt_offers_voicemail(self):
        system = analysis._messages(AgentConfig(), "Caller: hi")[0]["content"]
        self.assertIn("voicemail", system)
        self.assertIn("never choose do_not_call", system)


if __name__ == "__main__":
    unittest.main()
