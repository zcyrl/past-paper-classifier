"""Smoke tests for the Telegram bot front-end (telegram_bot.py / telegram_worker.py).

Like test_smoke.py these do NOT talk to Telegram and do not build booklets: they prove the bot module
imports, the worker answers `info` for a real subject in its own process, the default flow states line
up with the engine's expectations, and every screen renders with in-limit callback data.
"""
from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class BotModule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import telegram_bot as bot
        cls.bot = bot

    def test_subject_counts_do_not_crash(self):
        for key in self.bot.SUBJECTS:
            with self.subTest(subject=key):
                counts = self.bot.subject_counts(key)
                self.assertIn("questions", counts)

    def test_callback_data_within_telegram_limit(self):
        self.assertLessEqual(len(self.bot.cb("tst", "lenadd", "P1.+5").encode()), 64)

    def test_start_classifier_keyword_opens_menu(self):
        # typing "start classifier" in the chat behaves like /start
        bot = self.bot
        sent = []

        class FakeMessage:
            text = "Start Classifier"

            async def reply_text(self, text="", **kw):
                sent.append(text)

        class FakeUpdate:
            message = FakeMessage()
            callback_query = None

            class effective_user:
                id = 42

        class FakeContext:
            user_data = {}

        async def run():
            old = bot.is_allowed
            bot.is_allowed = lambda uid: True
            try:
                await bot.on_text(FakeUpdate(), FakeContext())
            finally:
                bot.is_allowed = old

        asyncio.run(run())
        self.assertTrue(sent and "Past Paper Classifier" in sent[0])

    def test_navigation_callbacks_and_not_modified_guard(self):
        # Regression: buttons built as cb(screen, sub) put the sub-screen in `action`
        # ("t|tst|units|"); tapping one used to re-render the same screen and surface Telegram's
        # "Message is not modified" as an error. Both the normalisation and the (case-insensitive)
        # guard are pinned here.
        bot = self.bot
        db = ROOT / "subjects" / "9990-psychology" / "data" / "classifier.db"
        if not db.exists():
            self.skipTest("psych_a library not present on this computer")

        class FakeQuery:
            def __init__(self, data):
                self.data = data
                self.edited = None

                class _Msg:
                    chat_id = 1
                    message_id = 2
                self.message = _Msg()

            async def answer(self, text="", show_alert=False):
                pass

            async def edit_message_text(self, text="", reply_markup=None, parse_mode=None):
                self.edited = text

        class FakeUpdate:
            message = None

            class effective_user:
                id = 42

            def __init__(self, query):
                self.callback_query = query

        class FakeContext:
            user_data = {"subject": "psych_a"}

        async def tap(data):
            query = FakeQuery(data)
            old = bot.is_allowed
            bot.is_allowed = lambda uid: True
            try:
                await bot.on_callback(FakeUpdate(query), FakeContext())
            finally:
                bot.is_allowed = old
            return query.edited or ""

        async def run():
            self.assertIn("Chapters", await tap("t|tst|chapters|"))
            self.assertIn("Paper type", await tap("t|bld|cat|"))
            self.assertIn("Papers</b>", await tap("t|tst|papers|"))

            class RaisingQuery:
                async def edit_message_text(self, **kw):
                    raise Exception("Message is not modified: specified new message content ...")
            await bot.edit(RaisingQuery(), ("same screen", None))   # must not raise

        asyncio.run(run())

    def test_test_step1_lists_chapters_flat_units_derived(self):
        # Regression: step 1 of "Make a test" listed only the syllabus units (chapters were hidden
        # behind a per-unit drill-down). Every subject now lists all its chapters flat; the topics
        # and units of the test are derived from the picked chapters.
        bot = self.bot
        db = ROOT / "subjects" / "ych11-chemistry-ial" / "data" / "classifier.db"
        if not db.exists():
            self.skipTest("chem_edexcel library not present on this computer")

        class FakeQuery:
            def __init__(self, data):
                self.data = data
                self.edited = None
                self.markup = None

                class _Msg:
                    chat_id = 1
                    message_id = 2
                self.message = _Msg()

            async def answer(self, text="", show_alert=False):
                pass

            async def edit_message_text(self, text="", reply_markup=None, parse_mode=None):
                self.edited = text
                self.markup = reply_markup

        class FakeUpdate:
            message = None

            class effective_user:
                id = 42

            def __init__(self, query):
                self.callback_query = query

        class FakeContext:
            def __init__(self, ud):
                self.user_data = ud

        async def run():
            info = await bot.get_info("chem_edexcel")
            self.assertTrue(info["test_chapters"])
            ud = {"subject": "chem_edexcel"}
            ctx = FakeContext(ud)
            chapters = info["test_chapters"]
            c0_name = chapters[0]["name"]
            c0_topics = chapters[0]["topics"]

            async def tap(data):
                query = FakeQuery(data)
                old = bot.is_allowed
                bot.is_allowed = lambda uid: True
                try:
                    await bot.on_callback(FakeUpdate(query), ctx)
                finally:
                    bot.is_allowed = old
                return query

            q = await tap("t|tst|go|")
            self.assertIn("Chapters:", q.edited)
            labels = [b.text for row in q.markup.inline_keyboard for b in row]
            self.assertIn("1 · Chapters", labels)
            q = await tap("t|tst|chapters|")
            self.assertIn("Chapters", q.edited)
            first_page = [b.text for row in q.markup.inline_keyboard for b in row]
            tag = ", ".join(f"U{n}" for n in chapters[0].get("units") or []) if chapters[0].get("unit") else ""
            expected_label = (f"✅ {tag} · {bot.trunc(c0_name, 38)}" if tag
                              else f"✅ {bot.trunc(c0_name, 40)}")
            self.assertIn(expected_label, first_page)
            t = ud["test"]
            self.assertEqual(t["chapters"], [])                      # starts as "all chapters"
            self.assertEqual(len(t["units"]), len(info["test_units"]))
            await tap("t|tst|togch|0")
            self.assertEqual(len(t["chapters"]), len(chapters) - 1)  # materialised minus the tapped one
            self.assertNotIn(c0_name, t["chapters"])
            self.assertFalse(set(c0_topics) & set(t["topics"]))
            await tap("t|tst|clearch|")
            self.assertEqual(t["chapters"], bot.NO_TOPICS)
            self.assertEqual(t["units"], [])
            self.assertEqual(t["topics"], [])
            await tap("t|tst|togch|0")
            self.assertEqual(t["chapters"], [c0_name])
            self.assertEqual(t["plan"], None)
            expected_units = [u["name"] for u in info["test_units"]
                              if any(tp["name"] in c0_topics for tp in u["topics"])]
            self.assertEqual(t["units"], expected_units)
            settings = bot.test_settings(info, t)
            self.assertEqual(settings["units"], expected_units)
            self.assertIn("Chapters: <b>1 of", bot.test_recap(info, t))

        asyncio.run(run())

    def test_0620_lists_show_topics_and_allow_topic_picks(self):
        # Regression: the chapter/unit lists showed only chapter (or unit) names - never the topics
        # inside them - and 0620's flat Adel scheme suppressed the U<n> tags entirely. For 0620 the
        # "Atomic Structure" chapter holds 2 topics from Units 1+2 and "Moles" is Stoichiometry &
        # the Mole; both lists now spell the topics out, tag the units, drill into a chapter with
        # Topics ▸, and a test can narrow to individual topics inside a chapter.
        bot = self.bot
        db = ROOT / "subjects" / "0620-chemistry" / "data" / "classifier.db"
        if not db.exists():
            self.skipTest("chem_o library not present on this computer")

        class FakeQuery:
            def __init__(self, data):
                self.data = data
                self.edited = None
                self.markup = None

                class _Msg:
                    chat_id = 1
                    message_id = 2
                self.message = _Msg()

            async def answer(self, text="", show_alert=False):
                pass

            async def edit_message_text(self, text="", reply_markup=None, parse_mode=None):
                self.edited = text
                self.markup = reply_markup

        class FakeUpdate:
            message = None

            class effective_user:
                id = 42

            def __init__(self, query):
                self.callback_query = query

        class FakeContext:
            def __init__(self, ud):
                self.user_data = ud

        async def run():
            info = await bot.get_info("chem_o")
            self.assertEqual([c["name"] for c in info["test_chapters"]][:1], ["Atomic Structure"])
            self.assertEqual(info["test_chapters"][0]["units"], [1, 2])
            ud = {"subject": "chem_o"}
            ctx = FakeContext(ud)

            async def tap(data):
                query = FakeQuery(data)
                old = bot.is_allowed
                bot.is_allowed = lambda uid: True
                try:
                    await bot.on_callback(FakeUpdate(query), ctx)
                finally:
                    bot.is_allowed = old
                return query

            def labels(q):
                return [b.text for row in q.markup.inline_keyboard for b in row]

            # test step 1: topics spelled out in the text, U-tags on the buttons, Topics ▸ present
            q = await tap("t|tst|chapters|")
            self.assertIn("Periodic Table", q.edited)
            self.assertIn("Stoichiometry", q.edited)
            self.assertTrue(any("U1, U2" in b for b in labels(q)), labels(q))
            self.assertIn("Topics ▸", labels(q))
            # drill into chapter 0 and exclude its second topic only
            q = await tap("t|tst|chtopics|0")
            self.assertIn("Physical Chemistry, Inorganic Chemistry", q.edited)
            self.assertIn("✅ Periodic Table & Trends", labels(q))
            await tap("t|tst|togtopic|0.1")
            t = ud["test"]
            self.assertNotIn("Periodic Table & Trends", t["topics"])
            self.assertIn("Atomic Structure", t["topics"])
            self.assertNotIn("Periodic Table & Trends", bot.test_settings(info, t)["topics"])
            self.assertIn("excluded", bot.test_recap(info, t))
            await tap("t|tst|togtopic|0.1")            # back in
            self.assertIn("Periodic Table & Trends", ud["test"]["topics"])
            # from Clear, tapping a topic of an excluded chapter includes the whole chapter
            await tap("t|tst|clearch|")
            await tap("t|tst|togtopic|0.1")
            self.assertEqual(ud["test"]["chapters"], ["Atomic Structure"])
            self.assertIn("Periodic Table & Trends", ud["test"]["topics"])
            await tap("t|tst|allch|")
            # booklet chapters: topics spelled out, Moles drills down to its topic, toggle stays there
            q = await tap("t|bld|chapters|")
            self.assertIn("Stoichiometry", q.edited)
            self.assertIn("Topics ▸", labels(q))
            q = await tap("t|bld|chtopics|7")
            self.assertIn("Moles", q.edited)
            self.assertIn("Stoichiometry", q.edited)
            self.assertTrue(any("Exclude this chapter" in b for b in labels(q)))
            q = await tap("t|bld|togchstay|7")
            self.assertTrue(any("Include this chapter" in b for b in labels(q)))
            self.assertNotIn("Moles", ud["build"]["picked_topics"])

        asyncio.run(run())

    def test_year_parsing(self):
        info = {"years_range": [2010, 2026]}
        self.assertEqual(self.bot.parse_years("2019-2025", info), [2019, 2025])
        self.assertEqual(self.bot.parse_years("2025 2019", info), [2019, 2025])
        self.assertIsNone(self.bot.parse_years("soon", info))


class WorkerInfo(unittest.TestCase):
    def test_worker_info_and_screens(self):
        bot = None
        import telegram_bot as telegram_bot_module
        bot = telegram_bot_module
        # only subjects with papers on this computer can answer meaningfully; psych_a is the reference one
        db = ROOT / "subjects" / "9990-psychology" / "data" / "classifier.db"
        if not db.exists():
            self.skipTest("psych_a library not present on this computer")

        async def run():
            info = await bot.get_info("psych_a")
            ud = {"subject": "psych_a"}
            bot.ensure_state(ud, info)
            self.assertIn("p1", info["categories"])
            self.assertTrue(info["test_papers"])
            self.assertTrue(info["test_units"])
            b = ud["build"]
            self.assertEqual(b["category"], info["categories"][0])
            self.assertEqual(bot.build_settings(b)["category"], b["category"])
            self.assertTrue(info["test_chapters"])
            t = ud["test"]
            self.assertEqual(len(t["units"]), len(info["test_units"]))
            for p in info["test_papers"]:
                self.assertIn(p["key"], t["lengths"])
            # every main screen renders (exercises the worker-backed ones too, incl. build_check)
            for coro in (bot.screen_subject_home(ud), bot.screen_library(ud), bot.screen_build_main(ud),
                         bot.screen_build_opts(ud), bot.screen_build_chapters(ud), bot.screen_test_main(ud),
                         bot.screen_test_chapters(ud), bot.screen_test_papers(ud), bot.screen_get_main(ud)):
                text, markup = await coro
                self.assertTrue(text)
                for row in markup.inline_keyboard:
                    for btn in row:
                        self.assertLessEqual(len(btn.callback_data.encode()), 64)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
