"""Studio project switcher search (2.9.11)."""

import unittest

from mwn_app.utilities import filter_projects, project_summary, search_matches

PROJECTS = [
    {"title": "Post Isha Khāṭirah Mortality #5", "clips": [{}, {}], "created": "2026-11-08T15:48"},
    {"title": "Jummah Prayer: The Quran's Outcomes", "clips": [], "created": "2026-11-25T18:16"},
    {"title": "Post Isha Khaterah Prophetic Oaths #4", "clips": [{}], "created": ""},
]


class ProjectSearchTests(unittest.TestCase):
    def test_summary(self):
        self.assertEqual(project_summary(PROJECTS[0]), "2 clips  ·  2026-11-08")
        self.assertEqual(project_summary(PROJECTS[1]), "Transcript · no clips yet  ·  2026-11-25")
        self.assertEqual(project_summary(PROJECTS[2]), "1 clip")

    def test_every_word_in_any_order_and_case(self):
        titles = [p["title"] for p in filter_projects(PROJECTS, "isha POST")]
        self.assertEqual(len(titles), 2)
        self.assertEqual(filter_projects(PROJECTS, "oaths 4")[0], PROJECTS[2])

    def test_accents_do_not_matter(self):
        self.assertEqual(filter_projects(PROJECTS, "khatirah"), [PROJECTS[0]])
        self.assertTrue(search_matches("Khāṭirah", "KHATIRAH"))

    def test_summary_is_searchable_and_empty_query_keeps_all(self):
        self.assertEqual(filter_projects(PROJECTS, "transcript"), [PROJECTS[1]])
        self.assertEqual(filter_projects(PROJECTS, "  "), PROJECTS)
        self.assertEqual(filter_projects(PROJECTS, "ramadan"), [])


if __name__ == "__main__":
    unittest.main()
