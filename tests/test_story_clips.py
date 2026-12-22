"""The one-request story route: story map, clip choice, completeness and strict scoring.

Every example comes from a saved talk. No test calls OpenAI or Ollama: the
model answers are mocked at ``clip_engine._analysis_chat_json``.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mwn_app import clip_engine
from mwn_app import story_clips as sc


def unit(start, end, flags, text):
    return {
        "start": start,
        "end": end,
        "text": text,
        "starts_cleanly": flags[0] == "1",
        "ends_cleanly": flags[1] == "1",
    }


# "Post Isha Khatera Stories of the Prophet #8", thought units 115-138
# (semantic-boundaries-v5): Jabir's clothing lesson, the speaker's reflection
# on awrah, and the start of the journey story.
PROPHET_8 = [
    unit(533.9, 535.1, "11", "حَتَّى فَرَغْنَا مِنَ الصَّلَةِ"),
    unit(
        536.3,
        551.7,
        "11",
        "فَقَالَ لِي يَا جَابِرْ إِن كَانَ وَاسِعًا فَخَالِفْ بَيْنَ طَرَفَيْهِ وَإِن كَانَ ضَيِّقًا "
        "فَاشْدُدْهُ عَلَى حَقْوِكَ If it's a big piece of fabric, then take one side and throw it on "
        "the other side and take this side and throw it on the other side, so you're covering "
        "your awrah.",
    ),
    unit(
        551.9,
        558.3,
        "01",
        "And if it's a small piece, then take it and cover it from your surrah, from your navel "
        "to your knee.",
    ),
    unit(559.7, 562.3, "11", "Pointing out to Jabir how he has to wear his clothes."),
    unit(562.3, 566.0, "11", "Again, I've never had to do anything like this in my life."),
    unit(566.3, 567.6, "11", "I've never had to point out to people."),
    unit(
        567.9,
        570.8,
        "01",
        "Because of the difference of the context of his life, عليه الصلاة والسلام.",
    ),
    unit(
        571.3,
        575.6,
        "11",
        "He had to teach them how to dress, how to use the clothing that they had, and how to "
        "make sure that they...",
    ),
    unit(576.3, 577.8, "11", "What still applies today is awrah."),
    unit(
        578.4,
        587.9,
        "11",
        "When you're praying, and you're coming in with your t-shirt and your pants, you have to "
        "make sure that you're wearing something under it that's long enough, so that when you "
        "make sujood, we don't all enjoy the view.",
    ),
    unit(
        589.2,
        592.6,
        "11",
        "You make sure that you're covering yourself, because it's not appropriate.",
    ),
    unit(
        592.7,
        595.7,
        "01",
        "That's why wearing a thawb is the easiest thing, because it doesn't matter what's under "
        "it, really.",
    ),
    unit(595.8, 597.8, "11", "You have no idea, and that's the whole point."),
    unit(598.7, 600.7, "01", "So if you're not going to wear it that way, then you have to cover."),
    unit(600.9, 602.4, "01", "So the Prophet ﷺ, even during prayer,"),
    unit(602.8, 605.2, "11", "he is teaching. Like, no, no, you're standing in the wrong place."),
    unit(
        605.3, 608.2, "11", "You're standing on the left side, you're supposed to be on the right."
    ),
    unit(
        608.3,
        611.8,
        "11",
        "You're standing on the left side and the right, you're supposed to stand behind me, and "
        "you're not dressing properly.",
    ),
    unit(
        611.8,
        616.5,
        "01",
        "So he would do all this during prayer, عليه الصلاة والسلام, to teach the Sahaba, which is "
        "why Jabhat is telling this young man.",
    ),
    unit(616.8, 619.9, "01", "And this is the last piece. قَالَ ثُمَّ سِرْنَا معَ رَسُولِ اللَّهِ صَلَى اللَّهِ"),
    unit(620.9, 624.4, "11", "وَكَانَ قُوتُ كُلِّ وَاحِلِّ مِنَّا فِي الْيَوْمِ تَمْرَهُ"),
    unit(625.0, 626.7, "11", "We went with him for the rest of the journey."),
    unit(626.7, 629.0, "11", "The قوت, meaning how much you were offered in terms of provision."),
    unit(629.4, 631.3, "11", "Each day we were given one date."),
]
for _index, _entry in enumerate(PROPHET_8):
    _entry["unit_id"] = _index

# "Humanity of the Prophet PBUH #2", units 62-65: the hadith's Arabic, then its
# English meaning on its own unit.
HUMANITY_DOOR = [
    unit(191.7, 192.7, "11", "Abu Haylam is coming."),
    unit(193.1, 197.5, "10", "فَقَالَ فَهَمُّوا بِالْرُّجُوعِ فَإِذَا بِأَبِ الْهَيْثَمِ مُقْبِلِ"),
    unit(197.5, 199.0, "01", "They want to turn back. Abu Haylam is coming."),
    unit(199.5, 200.6, "11", "فَقَالَ رضي الله عنه"),
]


def story(title, setup, events, payoff):
    return {
        "title": title,
        "people": ["Jabir"],
        "stands_alone": True,
        "setup_start_id": setup[0],
        "setup_end_id": setup[1],
        "events_start_id": events[0],
        "events_end_id": events[1],
        "payoff_start_id": payoff[0],
        "payoff_end_id": payoff[1],
    }


# Ruling story (units 0-5), the awrah reflection (8-15) and the journey (19-23).
RULING = story("Jabir's clothing lesson", (0, 0), (1, 2), (3, 5))
AWRAH = story("Awrah still applies", (8, 8), (9, 12), (13, 15))
JOURNEY = story("One date a day", (19, 19), (20, 21), (22, 23))


# Post copy for Jabir's clothing lesson (units 0-5); the tags use its words.
GOOD_CAPTION = (
    "When we stand in prayer, let us cover our awrah with care, whatever cloth we have. "
    "The Prophet ﷺ taught Jabir how to wear even a small piece of fabric properly."
)
GOOD_TAGS = ("#awrah", "#Jabir", "#fabric", "#navel", "#knee")


def scores(points=(30, 20, 15, 10, 5)):
    return {
        name: {"points": value, "reason": f"{name} reason"}
        for name, value in zip(sc.CRITERIA, points)
    }


def clip(story_no, first, last, problems=(), points=(30, 20, 15, 10, 5), **fields):
    return {
        "story": story_no,
        "start_unit_id": first,
        "end_unit_id": last,
        "lesson": f"lesson {first}-{last}",
        "caption": GOOD_CAPTION,
        "hashtags": list(GOOD_TAGS),
        "missing_at_start": "",
        "missing_at_end": "",
        "completeness": "complete",
        "gate_problems": list(problems),
        "scores": scores(points),
        **fields,
    }


def problem(gate, fails, reason):
    return {"gate": gate, "fails": fails, "reason": reason}


class CompactTalkTextTests(unittest.TestCase):
    def test_lines_are_id_and_text_with_time_markers(self):
        text = sc.compact_talk_text(PROPHET_8)
        lines = text.splitlines()
        self.assertEqual(lines[0], "[8:53]")
        self.assertEqual(lines[1], "0 حَتَّى فَرَغْنَا مِنَ الصَّلَةِ")
        self.assertNotIn("|", text)
        # A marker before the first unit of each 15 s period (9:30-9:44 here).
        self.assertIn("[9:31]\n7 He had to teach them", text)
        # 8:53, 9:11, 9:19, 9:31, 9:49, 10:00, 10:16 and the end marker.
        self.assertEqual(text.count("["), 8)
        self.assertTrue(lines[-1].startswith("[10:31] end"))

    def test_punctuation_only_units_are_left_out(self):
        entries = [
            unit(0, 1, "11", "Patience."),
            unit(1, 1.2, "00", ","),
            unit(1.2, 3, "11", "Yes."),
        ]
        self.assertEqual(sc.compact_talk_text(entries).splitlines()[1:3], ["0 Patience.", "2 Yes."])

    def test_system_prompt_is_the_same_for_every_talk(self):
        # Constant system text lets OpenAI reuse it from its prompt cache.
        sixty = sc.story_clips_messages(PROPHET_8, 60)
        ninety = sc.story_clips_messages(HUMANITY_DOOR, 90)
        self.assertEqual(sixty[0], ninety[0])
        self.assertTrue(ninety[1]["content"].startswith("Clip length limit: 90 s."))


class StoryMapValidationTests(unittest.TestCase):
    def test_valid_stories_are_kept_with_their_numbers(self):
        stories, problems = sc.validate_story_map({"stories": [RULING, AWRAH]}, PROPHET_8)
        self.assertEqual(problems, [])
        self.assertEqual(
            [(s["number"], s["start_unit_id"], s["end_unit_id"]) for s in stories],
            [(1, 0, 5), (2, 8, 15)],
        )
        self.assertEqual(stories[0]["payoff"], {"start_unit_id": 3, "end_unit_id": 5})

    def test_unknown_ids_are_dropped(self):
        stories, problems = sc.validate_story_map(
            {"stories": [story("Invented", (0, 1), (2, 3), (4, 99))]}, PROPHET_8
        )
        self.assertEqual(stories, [])
        self.assertIn("unknown unit IDs in payoff_end_id", problems[0])

    def test_parts_out_of_order_or_overlapping_are_dropped(self):
        stories, problems = sc.validate_story_map(
            {
                "stories": [
                    story("Overlap", (0, 2), (2, 3), (4, 5)),
                    story("Reversed", (5, 4), (6, 7), (8, 9)),
                ]
            },
            PROPHET_8,
        )
        self.assertEqual(stories, [])
        self.assertEqual(len(problems), 2)

    def test_overlapping_stories_keep_the_first(self):
        stories, problems = sc.validate_story_map(
            {"stories": [AWRAH, story("Inside", (10, 10), (11, 12), (13, 14))]}, PROPHET_8
        )
        self.assertEqual(len(stories), 1)
        self.assertIn("overlaps", problems[0])

    def test_non_map_answer(self):
        self.assertEqual(
            sc.validate_story_map([], PROPHET_8), ([], ["the answer has no story list"])
        )

    def test_readable_map_lists_times_and_words(self):
        stories, _ = sc.validate_story_map({"stories": [RULING]}, PROPHET_8)
        readable = sc.readable_story_map(stories, PROPHET_8)[0]
        self.assertEqual((readable["start"], readable["end"]), (533.9, 567.6))
        self.assertTrue(readable["last_words"].endswith("point out to people."))


class ClipChoiceTests(unittest.TestCase):
    def choose(self, clips, stories=(RULING, AWRAH, JOURNEY), max_seconds=60):
        answer = {"stories": list(stories), "clips": clips}
        valid, _ = sc.validate_story_map(answer, PROPHET_8)
        return sc.clips_from_answer(answer, valid, PROPHET_8, max_seconds)

    def test_whole_story_and_beat(self):
        awrah_and_prayer = story("Awrah and prayer", (8, 8), (9, 13), (14, 18))
        chosen, rejected = self.choose(
            [clip(1, 0, 5), clip(2, 8, 15)], stories=(RULING, awrah_and_prayer)
        )
        self.assertEqual(
            [(c["first"], c["last"], c["kind"]) for c in chosen], [(0, 5, "story"), (8, 15, "beat")]
        )
        self.assertEqual(rejected, [])
        self.assertEqual(chosen[0]["evaluation"]["scores"]["engagement"]["points"], 10)

    def test_clip_outside_its_story_or_unknown_story_is_rejected(self):
        chosen, rejected = self.choose([clip(1, 0, 8), clip(9, 8, 13), clip(2, 13, 99)])
        self.assertEqual(chosen, [])
        self.assertEqual(
            [r["reason"] for r in rejected],
            [
                "outside its story",
                "its story is missing or was invalid",
                "unknown or reversed unit IDs",
            ],
        )

    def test_a_clip_a_viewer_cannot_follow_is_rejected(self):
        # The completeness check: what a first-time viewer would still miss.
        chosen, rejected = self.choose(
            [
                clip(
                    2,
                    8,
                    13,
                    missing_at_end="the rule for wearing a thawb comes later",
                    completeness="cannot_follow",
                )
            ]
        )
        self.assertEqual(chosen, [])
        self.assertEqual(rejected[0]["rejected_at"], "completeness")
        self.assertEqual(
            rejected[0]["reason"],
            "a first-time viewer cannot follow it: end: the rule for wearing a thawb comes later",
        )
        self.assertEqual((rejected[0]["start"], rejected[0]["end"]), (576.3, 600.7))

    def test_a_minor_gap_keeps_the_clip_and_records_it(self):
        # Real notes that rejected clips before 2.8.16, although viewers can
        # infer the answer: "does not identify who offered Musa the extra years".
        note = "The clip does not identify who offered Musa the extra years."
        chosen, rejected = self.choose(
            [clip(1, 0, 5, missing_at_start=note, completeness="minor_gap")]
        )
        self.assertEqual(rejected, [])
        self.assertEqual(chosen[0]["completeness"], "minor_gap")
        self.assertEqual(chosen[0]["missing"], f"start: {note}")

    def test_missing_text_without_a_level_counts_as_minor(self):
        answer_clip = clip(1, 0, 5, missing_at_start="which hadith")
        answer_clip.pop("completeness")
        chosen, _ = self.choose([answer_clip])
        self.assertEqual(chosen[0]["completeness"], "minor_gap")

    def test_prompt_asks_for_a_clip_per_story_and_every_beat(self):
        self.assertIn("one clip for EVERY story that fits", sc.STORY_CLIPS_SYSTEM)
        # Mortality #1 was mapped as one 411 s story and gave 1 clip ("its best beat").
        self.assertIn("EACH of its complete beats", sc.STORY_CLIPS_SYSTEM)
        self.assertNotIn("Fewer clips are better", sc.STORY_CLIPS_SYSTEM)

    def test_short_story_is_not_padded_with_the_next_story(self):
        # Units 19-23 last 14.5 s; padding them would pull in other material.
        chosen, rejected = self.choose([clip(3, 19, 23)])
        self.assertEqual(chosen, [])
        self.assertIn("no complete 25-60 s range", rejected[0]["reason"])

    def test_unclean_edge_moves_outward_only(self):
        # Units 14 "So the Prophet ﷺ, even during prayer," and 13 do not start
        # cleanly; the start moves back to 12, never forward into the story.
        teaching = story("Teaching in prayer", (12, 13), (14, 18), (19, 23))
        chosen, _ = self.choose([clip(1, 14, 23)], stories=(teaching,))
        self.assertEqual((chosen[0]["first"], chosen[0]["last"]), (12, 23))

    def test_duplicate_ranges_are_kept_once(self):
        chosen, _ = self.choose([clip(1, 0, 5), clip(1, 0, 5)])
        self.assertEqual(len(chosen), 1)


class ReachBackToSetupTests(unittest.TestCase):
    """A clip opening on an unnamed "he" after its story's set-up moves back to it."""

    # Story: "Pointing out to Jabir how he has to wear his clothes." (unit 3)
    # through unit 15; unit 7 opens "He had to teach them how to dress…".
    teaching = {"start_unit_id": 3, "end_unit_id": 15}

    def test_moves_back_when_it_fits(self):
        self.assertEqual(
            sc.reach_back_to_setup(PROPHET_8, self.teaching, (7, 15), 60),
            ((3, 15), sc.EXTENDED_NOTE),
        )

    def test_flags_when_it_does_not_fit(self):
        self.assertEqual(
            sc.reach_back_to_setup(PROPHET_8, self.teaching, (7, 15), 40),
            ((7, 15), sc.MID_STORY_NOTE),
        )

    def test_leaves_clean_openings_and_story_starts_alone(self):
        # "What still applies today is awrah." names no one with a pronoun.
        self.assertEqual(
            sc.reach_back_to_setup(PROPHET_8, self.teaching, (8, 15), 60), ((8, 15), "")
        )
        self.assertEqual(
            sc.reach_back_to_setup(PROPHET_8, self.teaching, (3, 15), 60), ((3, 15), "")
        )


class OpeningFromStoryAnswerTests(unittest.TestCase):
    """The story answer names an opening "he" without the two extra requests."""

    def candidate(self, answer):
        return {
            "text": "He had to teach them how to dress.",
            "context_before": "Pointing out to Jabir how he has to wear his clothes.",
            "context_echoes": [],
            "opening_refers_to": answer,
        }

    def test_grounded_name_is_used(self):
        item = self.candidate("Jabir")
        self.assertTrue(clip_engine._opening_from_story_answer(item))
        self.assertEqual((item["context_status"], item["context_label"]), ("named", "Jabir"))

    def test_name_not_said_before_the_clip_falls_back(self):
        # Never shown on screen unless the transcript says it (user decision).
        self.assertFalse(clip_engine._opening_from_story_answer(self.candidate("Abu Bakr")))
        self.assertFalse(clip_engine._opening_from_story_answer(self.candidate("")))

    def test_not_one_person_is_clear(self):
        item = self.candidate("not a person")
        self.assertTrue(clip_engine._opening_from_story_answer(item))
        self.assertEqual(item["context_status"], "clear")

    def test_no_opening_pronoun_needs_nothing(self):
        item = self.candidate("")
        item["text"] = "What still applies today is awrah."
        self.assertTrue(clip_engine._opening_from_story_answer(item))
        self.assertNotIn("context_status", item)


class DeterministicGateTests(unittest.TestCase):
    def test_g1_start_on_translation_of_the_quote(self):
        self.assertEqual(
            sc.quote_gate(HUMANITY_DOOR, 2, 3),
            "starts on the translation of the Arabic quote before it",
        )

    def test_g1_end_inside_recitation(self):
        # Ending at unit 19 cuts "قَالَ ثُمَّ سِرْنَا …" off from unit 20.
        self.assertEqual(sc.quote_gate(PROPHET_8, 8, 19), "ends inside an Arabic recitation")

    def test_g1_end_before_translation(self):
        self.assertEqual(
            sc.quote_gate(PROPHET_8, 8, 20), "ends before the translation of its Arabic quote"
        )

    def test_g1_complete_quote_passes(self):
        self.assertEqual(sc.quote_gate(PROPHET_8, 0, 3), "")
        self.assertEqual(sc.quote_gate(PROPHET_8, 8, 21), "")
        # An honorific before the start is not a quote.
        self.assertEqual(sc.quote_gate(PROPHET_8, 7, 13), "")

    def test_g2_recitation_without_meaning(self):
        text = " ".join(entry["text"] for entry in PROPHET_8[15:21])
        self.assertIn("no English meaning", sc.translation_gate(text))

    def test_g2_translated_recitation_passes(self):
        self.assertEqual(sc.translation_gate(" ".join(e["text"] for e in PROPHET_8[0:4])), "")
        self.assertEqual(sc.translation_gate(" ".join(e["text"] for e in PROPHET_8[18:22])), "")

    def test_g2_honorifics_and_short_duas_need_no_translation(self):
        # Real clip endings: Mortality #1 and Jummah.
        self.assertEqual(
            sc.translation_gate("two or three decades after he passed away عليه السلام"), ""
        )
        self.assertEqual(sc.translation_gate("I will say You are all المستغفرين استغفر الله"), "")

    def test_g2_closing_dua_without_meaning(self):
        # Stories of the Prophet #1, the closing lines of a baseline clip.
        text = (
            "may we all embrace that sunnah of his life عليه الصلاة بحمدك سنوه لا إله إلا أن "
            "تستغفلت إليك وصلى الله وسلم وبارك على نبينا thank you"
        )
        self.assertIn("no English meaning", sc.translation_gate(text))


class StrictScoreTests(unittest.TestCase):
    def evaluation(self, problems=(), points=(30, 20, 15, 10, 5)):
        return {"gate_problems": list(problems), "scores": scores(points)}

    def test_criteria_are_added_by_the_code(self):
        result = sc.strict_score(self.evaluation(), {})
        self.assertTrue(result["passed"])
        self.assertEqual(result["score"], 80)
        self.assertEqual(result["low_criteria"], [])

    def test_failed_model_gate_rejects_whatever_the_score(self):
        # A ruling cut before its condition (G4), as in a clip ending at unit 1.
        result = sc.strict_score(
            self.evaluation(
                [problem("G4", True, "drops the small-cloth condition")], (35, 25, 20, 15, 5)
            ),
            {},
        )
        self.assertFalse(result["passed"])
        self.assertEqual(result["score"], 100)
        self.assertEqual(
            result["gates_failed"], ["G4 Rulings in context: drops the small-cloth condition"]
        )

    def test_deterministic_failure_overrides_a_model_pass(self):
        result = sc.strict_score(self.evaluation(), {"G1": "ends inside an Arabic recitation"})
        self.assertEqual(
            result["gates_failed"], ["G1 Complete quote: ends inside an Arabic recitation"]
        )

    def test_uncertain_review_gates_flag_but_pass(self):
        # "I could be wrong, but that's my theory" (Humanity #2): theory or hadith?
        result = sc.strict_score(
            self.evaluation(
                [
                    problem("G3", False, "speaker's theory or the hadith?"),
                    problem("G1", False, "unclear"),
                ]
            ),
            {},
        )
        self.assertTrue(result["passed"])
        self.assertEqual(
            result["review_reasons"],
            ["G3 Faithful to the speaker uncertain: speaker's theory or the hadith?"],
        )

    def test_points_are_clamped_and_audio_problem_zeroes_clean_audio(self):
        result = sc.strict_score(
            self.evaluation(points=(90, 20, 15, 10, 5)), {}, audio_problem=True
        )
        self.assertEqual(result["criteria"]["story_complete"]["points"], 35)
        self.assertEqual(result["criteria"]["clean_audio"]["points"], 0)
        self.assertEqual(result["score"], 80)

    def test_low_criteria_are_named(self):
        result = sc.strict_score(self.evaluation(points=(10, 20, 15, 10, 5)), {})
        self.assertEqual(result["low_criteria"], ["story_complete 10/35: story_complete reason"])

    def test_missing_scores_fail(self):
        result = sc.strict_score(None, {})
        self.assertFalse(result["passed"])
        self.assertEqual(result["gates_failed"], ["scores: no answer"])


class StoryRouteTests(unittest.TestCase):
    """``_two_pass_highlight_scores`` end to end with mocked ChatGPT answers."""

    def run_route(self, answers, max_seconds=60, referent=None):
        calls = []

        def model(messages, schema, *args, **kwargs):
            label = kwargs.get("label")
            calls.append((label, kwargs))
            answer = answers[label]
            if isinstance(answer, Exception):
                raise answer
            return answer, "gpt-test"

        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "t.highlights.json"
            story_map = Path(folder) / "story_map.json"
            with (
                patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}),
                patch.object(clip_engine.jobs, "model", return_value="gpt-test"),
                patch.object(clip_engine, "_analysis_chat_json", side_effect=model),
                patch.object(clip_engine, "_ollama_model_candidates", return_value=["qwen"]),
                patch.object(
                    clip_engine,
                    "resolve_referent",
                    return_value=referent or {"status": "named", "label": "Jabir"},
                ),
            ):
                clips = clip_engine._two_pass_highlight_scores(
                    PROPHET_8, max_seconds, cache, story_map_path=story_map
                )
            saved = json.loads(cache.read_text(encoding="utf-8"))
            mapped = (
                json.loads(story_map.read_text(encoding="utf-8")) if story_map.exists() else None
            )
        return clips, saved, mapped, calls

    def test_one_request_gives_map_clips_and_scores(self):
        answer = {
            "stories": [RULING, AWRAH, JOURNEY],
            "clips": [
                clip(1, 0, 5),
                clip(2, 8, 15, [problem("G4", True, "rule without its exception")]),
                clip(3, 19, 23),
            ],
        }
        clips, saved, mapped, calls = self.run_route({"story clips": answer})
        self.assertEqual([(c["start"], c["end"], c["score"]) for c in clips], [(533.9, 567.6, 80)])
        self.assertFalse(clips[0]["needs_review"])
        self.assertEqual(clips[0]["summary"], "lesson 0-5")
        self.assertEqual(saved["route"], "story map")
        self.assertEqual(saved["gate_rejections"]["G4"], 1)
        by_start = {item["start"]: item for item in saved["considered"]}
        self.assertTrue(by_start[533.9]["selected"])
        self.assertEqual(by_start[576.3]["rejected_at"], "gates")
        self.assertTrue(by_start[576.3]["gates_failed"][0].startswith("G4 Rulings in context"))
        # The 14.5 s journey story has no 25-60 s range with clean edges.
        self.assertEqual(by_start[616.8]["rejected_at"], "story map")
        self.assertEqual(mapped["stories"][0]["title"], "Jabir's clothing lesson")
        # One ChatGPT request, which never falls back to the local model.
        self.assertEqual([label for label, _ in calls], ["story clips"])
        self.assertIs(calls[0][1]["allow_local"], False)
        self.assertEqual(calls[0][1]["reasoning_effort"], "medium")

    def test_back_to_back_stories_are_both_kept(self):
        # Jummah "The Quran's Outcomes", 2.8.16 check run: stories at 792-854 s
        # and 854-913 s both passed (93, 96) but the 10 s reel gap dropped one.
        first_half = story("Clothing lesson", (0, 0), (1, 2), (3, 5))
        # The two clips here are 3.7 s apart (567.6 -> 571.3 s).
        second_half = story("Teaching in prayer", (7, 8), (9, 12), (13, 15))
        answer = {"stories": [first_half, second_half], "clips": [clip(1, 0, 5), clip(2, 7, 15)]}
        clips, saved, _, _ = self.run_route({"story clips": answer})
        self.assertEqual([(c["start"], c["end"]) for c in clips], [(533.9, 567.6), (571.3, 605.2)])

    def test_overlapping_clips_keep_the_better_one(self):
        whole = story("Whole lesson", (0, 3), (4, 9), (10, 13))
        answer = {
            "stories": [whole],
            "clips": [clip(1, 0, 5), clip(1, 4, 13, points=(20, 15, 10, 10, 5))],
        }
        clips, saved, _, _ = self.run_route({"story clips": answer}, max_seconds=120)
        self.assertEqual([(c["start"], c["end"]) for c in clips], [(533.9, 567.6)])
        dropped = [c for c in saved["considered"] if not c["selected"]]
        self.assertTrue(dropped[0]["rejected_at"].startswith("not selected: overlaps"))

    def test_borderline_score_is_kept_and_flagged(self):
        answer = {"stories": [RULING], "clips": [clip(1, 0, 5, points=(25, 15, 12, 7, 3))]}
        clips, _, _, _ = self.run_route({"story clips": answer})
        self.assertEqual(clips[0]["score"], 62)
        self.assertTrue(clips[0]["needs_review"])
        self.assertIn("within 5 of the cut-off", clips[0]["review_reasons"][0])

    def test_name_check_runs_only_for_selected_clips(self):
        # Unit 7 opens "He had to teach them…". Its clip scores below the
        # cut-off, so its "he" is never sent for the two-answer check.
        low = clip(2, 7, 15, points=(10, 10, 5, 5, 5))
        answer = {
            "stories": [RULING, story("Teaching", (7, 8), (9, 12), (13, 15))],
            "clips": [clip(1, 0, 5), low],
        }
        with patch.object(clip_engine, "resolve_referent") as resolve:
            self.run_route({"story clips": answer})
        resolve.assert_not_called()

    def test_story_answer_names_the_opening_without_extra_requests(self):
        teaching = story("Teaching", (7, 8), (9, 12), (13, 15))
        # "He had to teach them…": the transcript before names Jabir.
        answer = {"stories": [teaching], "clips": [clip(1, 7, 15, opening_refers_to="Jabir")]}
        with patch.object(clip_engine, "resolve_referent") as resolve:
            clips, _, _, calls = self.run_route({"story clips": answer})
        resolve.assert_not_called()
        self.assertEqual([label for label, _ in calls], ["story clips"])
        self.assertEqual(clips[0]["context_label"], "Jabir")

    def test_mid_story_start_moves_back_and_is_recorded(self):
        whole = story("Clothing lesson", (3, 4), (5, 9), (10, 15))
        answer = {"stories": [whole], "clips": [clip(1, 7, 15, opening_refers_to="Jabir")]}
        clips, saved, _, _ = self.run_route({"story clips": answer})
        self.assertEqual((clips[0]["start"], clips[0]["end"]), (559.7, 605.2))
        self.assertEqual(saved["considered"][0]["start_note"], sc.EXTENDED_NOTE)

    def test_unconfirmed_opening_person_fails_g5(self):
        teaching = story("Teaching", (7, 8), (9, 12), (13, 15))
        answer = {"stories": [teaching], "clips": [clip(1, 7, 15)]}
        clips, saved, _, _ = self.run_route(
            {"story clips": answer}, referent={"status": "unresolved", "label": ""}
        )
        self.assertEqual(clips, [])
        self.assertEqual(saved["gate_rejections"]["G5"], 1)
        self.assertEqual(saved["considered"][0]["rejected_at"], "gates")

    def test_failure_falls_back_to_local_windows_without_chatgpt(self):
        answers = {
            "story clips": RuntimeError("HTTP 429"),
            "pass1 chunk 1/1": {
                "summary": "s",
                "topics": [],
                "candidates": [
                    {
                        "start_unit_id": 0,
                        "end_unit_id": 5,
                        "reason": "r",
                        "hook": "h",
                        "summary": "s",
                        "starts_cleanly": True,
                        "ends_cleanly": True,
                    }
                ],
            },
            "pass2 ranking": {"ranked": [{"candidate_id": 1, "score": 75, "reason": "complete"}]},
        }
        clips, saved, mapped, calls = self.run_route(answers)
        self.assertEqual(saved["route"], "windows")
        self.assertEqual(clips[0]["score"], 75)
        self.assertIsNone(mapped)
        # Every window request went straight to the local model.
        self.assertTrue(all(kwargs.get("use_openai") is False for label, kwargs in calls[1:]))

    def test_no_key_never_asks_for_a_story_map(self):
        labels = []

        def model(messages, schema, *args, **kwargs):
            labels.append(kwargs.get("label"))
            if kwargs.get("label", "").startswith("pass1"):
                return {"summary": "s", "topics": [], "candidates": []}, "qwen"
            return {"ranked": []}, "qwen"

        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": ""}),
            patch.object(clip_engine, "_ollama_model_candidates", return_value=["qwen"]),
            patch.object(clip_engine, "_analysis_chat_json", side_effect=model),
        ):
            self.assertEqual(clip_engine._two_pass_highlight_scores(PROPHET_8, 60), [])
        self.assertNotIn("story clips", labels)

    def test_whole_talk_request_does_not_fall_back_to_local(self):
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}),
            patch.object(clip_engine, "_request_openai_post", side_effect=RuntimeError("HTTP 429")),
            patch.object(clip_engine, "_ollama_chat_json") as local,
        ):
            with self.assertRaises(RuntimeError):
                clip_engine._analysis_chat_json([], {}, None, None, 20, allow_local=False)
        local.assert_not_called()
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}), self.assertRaises(RuntimeError):
            clip_engine._analysis_chat_json([], {}, None, None, 20, allow_local=False)

    def test_use_openai_false_skips_chatgpt(self):
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}),
            patch.object(clip_engine, "_request_openai_post") as openai,
            patch.object(clip_engine, "_ollama_chat_json", return_value=({"ok": 1}, "qwen")),
        ):
            result = clip_engine._analysis_chat_json([], {}, ["qwen"], None, 20, use_openai=False)
        self.assertEqual(result, ({"ok": 1}, "qwen"))
        openai.assert_not_called()


class NoAutomaticPostCopyTests(unittest.TestCase):
    """2.9.6: the story request writes no post copy; it is made only on request."""

    def test_story_request_asks_for_no_post_copy(self):
        clip_properties = sc.STORY_CLIPS_SCHEMA["properties"]["clips"]["items"]["properties"]
        self.assertNotIn("caption", clip_properties)
        self.assertNotIn("hashtags", clip_properties)
        self.assertNotIn("POST", sc.STORY_CLIPS_SYSTEM)
        self.assertNotIn("hashtags", sc.STORY_CLIPS_SYSTEM)

    def test_story_clip_has_no_post_draft(self):
        answer = {"stories": [RULING], "clips": [clip(1, 0, 5)]}
        clips, _, _, _ = StoryRouteTests().run_route({"story clips": answer})
        self.assertNotIn("post_draft", clips[0])

    def test_post_rules_match_the_app_limit(self):
        self.assertEqual(sc.POST_MAX_CHARACTERS, clip_engine.POST_MAX_CHARACTERS)


class CheaperModelTests(unittest.TestCase):
    def test_app_uses_the_cheaper_model(self):
        from mwn_app import config

        self.assertEqual(config.OPENAI_RESPONSE_MODEL, "gpt-6.2-sol")

    def test_changing_the_model_reruns_the_analysis(self):
        answer = {"stories": [RULING], "clips": [clip(1, 0, 5)]}
        calls = []

        def model(messages, schema, *args, **kwargs):
            calls.append(kwargs.get("label"))
            return answer, "m"

        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "t.highlights.json"
            for name in ("gpt-6-astra", "gpt-6-astra", "gpt-6.2-sol"):
                with (
                    patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}),
                    patch.object(clip_engine.jobs, "model", return_value=name),
                    patch.object(clip_engine, "_analysis_chat_json", side_effect=model),
                ):
                    clip_engine._two_pass_highlight_scores(PROPHET_8, 60, cache)
        # The second run reused the cache; the new model asked again.
        self.assertEqual(calls, ["story clips", "story clips"])


class OpenAIUsageTests(unittest.TestCase):
    def test_every_response_is_logged_without_text(self):
        from mwn_app import openai_usage

        payload = {
            "usage": {
                "input_tokens": 3900,
                "input_tokens_details": {"cached_tokens": 1024},
                "output_tokens": 2100,
                "output_tokens_details": {"reasoning_tokens": 900},
                "total_tokens": 6000,
            },
            "output": [{"content": [{"text": "secret transcript words"}]}],
        }
        with tempfile.TemporaryDirectory() as folder:
            before = openai_usage.total_tokens()
            with patch.object(openai_usage, "APP_DIR", Path(folder)):
                numbers = openai_usage.record("story_clips", "gpt-test", payload)
                line = (Path(folder) / openai_usage.USAGE_LOG).read_text(encoding="utf-8")
        self.assertEqual(numbers["cached_input_tokens"], 1024)
        self.assertEqual(numbers["reasoning_tokens"], 900)
        self.assertEqual(openai_usage.total_tokens() - before, 6000)
        logged = json.loads(line)
        self.assertEqual((logged["label"], logged["total_tokens"]), ("story_clips", 6000))
        self.assertNotIn("secret", line)

    def test_post_request_records_usage(self):
        from mwn_app import openai_usage

        class Response:
            def __init__(self, payload):
                self.payload = payload

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(self.payload).encode("utf-8")

        payload = {
            "status": "completed",
            "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            "output": [
                {"type": "message", "content": [{"type": "output_text", "text": '{"a": 1}'}]}
            ],
        }
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}),
            patch.object(clip_engine.urllib.request, "urlopen", return_value=Response(payload)),
            patch.object(openai_usage, "record") as record,
        ):
            self.assertEqual(
                clip_engine._request_openai_post([], {}, schema_name="story_clips"), {"a": 1}
            )
        record.assert_called_once()
        self.assertEqual(record.call_args.args[0], "story_clips")


if __name__ == "__main__":
    unittest.main()
