import tempfile
import unittest
from pathlib import Path

import skill_manager
from carvy.skills import Skill, SkillRegistry, format_skill_context


def write_skill(directory, filename, *, name, triggers, mode="any", body="Instructions"):
    path = Path(directory) / filename
    path.write_text(
        "---\n"
        f"name: {name}\n"
        "description: test skill\n"
        f"triggers: {triggers}\n"
        f"mode: {mode}\n"
        "---\n\n"
        f"{body}\n",
        encoding="utf-8",
    )
    return path


class SkillRegistryTests(unittest.TestCase):
    def test_discovers_frontmatter_and_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_skill(tmp, "demo.md", name="demo", triggers="alpha, beta", mode="tools")
            registry = SkillRegistry(tmp)

            skills = registry.discover()

            self.assertEqual(len(skills), 1)
            self.assertEqual(skills[0].name, "demo")
            self.assertEqual(skills[0].triggers, ["alpha", "beta"])
            self.assertEqual(skills[0].mode, "tools")

    def test_invalid_mode_falls_back_to_any(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_skill(tmp, "demo.md", name="demo", triggers="alpha", mode="nonsense")
            registry = SkillRegistry(tmp)

            self.assertEqual(registry.discover()[0].mode, "any")

    def test_reloads_when_a_skill_file_is_added(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_skill(tmp, "one.md", name="one", triggers="one")
            registry = SkillRegistry(tmp)
            self.assertEqual([skill.name for skill in registry.discover()], ["one"])

            write_skill(tmp, "two.md", name="two", triggers="two")

            self.assertEqual(
                [skill.name for skill in registry.discover()], ["one", "two"]
            )

    def test_duplicate_names_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_skill(tmp, "one.md", name="same", triggers="one")
            write_skill(tmp, "two.md", name="same", triggers="two")
            registry = SkillRegistry(tmp)

            skills = registry.discover()

            self.assertEqual(len(skills), 1)
            self.assertTrue(any("Duplicate" in warning for warning in registry.warnings))

    def test_select_adds_browser_navigation_companion(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_skill(tmp, "browser.md", name="browser_navigation", triggers="browser")
            write_skill(tmp, "form.md", name="form_filling", triggers="form")
            registry = SkillRegistry(tmp)

            names = [skill.name for skill in registry.select("fill this form")]

            self.assertEqual(names[0], "form_filling")
            self.assertIn("browser_navigation", names)

    def test_select_respects_max_skills(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_skill(tmp, "one.md", name="one", triggers="alpha")
            write_skill(tmp, "two.md", name="two", triggers="alpha")
            write_skill(tmp, "three.md", name="three", triggers="alpha")
            registry = SkillRegistry(tmp)

            self.assertEqual(len(registry.select("alpha", max_skills=2)), 2)

    def test_format_skill_context_has_markers_and_budget(self):
        skills = [
            Skill("a", "", ["x"], "A" * 1000, "", mode="tools"),
            Skill("b", "", ["y"], "B" * 1000, "", mode="tools"),
        ]

        text = format_skill_context(skills, max_chars=600)

        self.assertIsNotNone(text)
        self.assertLessEqual(len(text), 600)
        self.assertIn("[ACTIVE SKILLS SELECTED BY SKILL MANAGER]", text)
        self.assertIn("truncated", text)

    def test_empty_skills_return_none(self):
        self.assertIsNone(format_skill_context([]))

    def test_skill_manager_wrapper_exports_helpers(self):
        self.assertTrue(skill_manager.discover_skills())
        self.assertIsNone(skill_manager.format_skills_for_prompt([]))


if __name__ == "__main__":
    unittest.main()
