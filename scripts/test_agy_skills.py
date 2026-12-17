#!/usr/bin/env python3
"""Tests for the reversible Antigravity CLI skill-link helper."""

import os
import pathlib
import subprocess
import sys
import tempfile
import unittest


SCRIPT = pathlib.Path(__file__).with_name("agy_skills.py")


class AgySkillsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.source = self.root / "checkout" / "skills"
        self.target = self.root / "home" / ".gemini" / "skills"
        self.config_dir = self.root / "config"
        self.source.mkdir(parents=True)
        for name in ("alpha", "beta"):
            folder = self.source / name
            folder.mkdir()
            (folder / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: Synthetic test skill.\n---\n",
                encoding="utf-8",
            )
        (self.source / "not-a-skill").mkdir()
        (self.source / "README.md").write_text("not a skill\n", encoding="utf-8")

    def run_helper(self, action, *options, env=None):
        run_env = {**os.environ, "AGENT_SKILLS_CONFIG_DIR": str(self.config_dir)}
        if env:
            run_env.update(env)
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                action,
                "--source",
                str(self.source),
                "--target",
                str(self.target),
                *options,
            ],
            capture_output=True,
            text=True,
            env=run_env,
        )

    def test_default_target_is_the_antigravity_cli_user_skill_folder(self):
        home = self.root / "home"
        env = {**os.environ, "HOME": str(home), "AGENT_SKILLS_CONFIG_DIR": str(self.config_dir)}

        result = subprocess.run(
            [sys.executable, str(SCRIPT), "link", "--source", str(self.source)],
            capture_output=True,
            text=True,
            env=env,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((home / ".gemini" / "skills" / "alpha").is_symlink())
        self.assertFalse((home / ".gemini" / "config").exists())

    def test_dry_run_reports_links_without_writing(self):
        result = self.run_helper("link", "--dry-run")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("would-link alpha", result.stdout)
        self.assertIn("would-link beta", result.stdout)
        self.assertFalse(self.target.exists())

    def test_link_is_live_idempotent_and_leaves_settings_untouched(self):
        settings = self.target.parent / "settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text('{"custom":{"keep":true}}\n', encoding="utf-8")

        first = self.run_helper("link")
        second = self.run_helper("link")

        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("linked alpha", first.stdout)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("already-linked alpha", second.stdout)
        for name in ("alpha", "beta"):
            link = self.target / name
            self.assertTrue(link.is_symlink())
            self.assertEqual(link.resolve(), (self.source / name).resolve())
        (self.source / "alpha" / "SKILL.md").write_text("updated\n", encoding="utf-8")
        self.assertEqual((self.target / "alpha" / "SKILL.md").read_text(encoding="utf-8"), "updated\n")
        self.assertEqual(settings.read_text(encoding="utf-8"), '{"custom":{"keep":true}}\n')
        self.assertFalse((self.target / "not-a-skill").exists())

    def test_status_is_read_only_and_distinguishes_missing_links(self):
        result = self.run_helper("status")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("missing alpha", result.stdout)
        self.assertFalse(self.target.exists())

    def test_collision_aborts_without_overwriting_or_partial_links(self):
        self.target.mkdir(parents=True)
        collision = self.target / "alpha"
        collision.mkdir()
        marker = collision / "keep.txt"
        marker.write_text("keep\n", encoding="utf-8")

        result = self.run_helper("link")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("conflict alpha", result.stdout)
        self.assertEqual(marker.read_text(encoding="utf-8"), "keep\n")
        self.assertFalse((self.target / "beta").exists())

    def test_unlink_removes_only_links_to_the_selected_source(self):
        linked = self.run_helper("link")
        self.assertEqual(linked.returncode, 0, linked.stderr)
        unrelated = self.target / "custom"
        unrelated.mkdir()
        marker = unrelated / "keep.txt"
        marker.write_text("keep\n", encoding="utf-8")

        result = self.run_helper("unlink")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("unlinked alpha", result.stdout)
        self.assertFalse((self.target / "alpha").is_symlink())
        self.assertFalse((self.target / "beta").is_symlink())
        self.assertEqual(marker.read_text(encoding="utf-8"), "keep\n")

    def test_unlink_removes_stale_links_after_source_skills_are_deleted(self):
        linked = self.run_helper("link")
        self.assertEqual(linked.returncode, 0, linked.stderr)
        readme_link = self.target / "README.md"
        readme_link.symlink_to(self.source / "README.md")
        non_skill_link = self.target / "not-a-skill"
        non_skill_link.symlink_to(self.source / "not-a-skill", target_is_directory=True)
        (self.source / "alpha" / "SKILL.md").unlink()
        (self.source / "alpha").rmdir()
        # An ignored leftover keeps the deleted skill's folder on disk without its SKILL.md.
        (self.source / "beta" / "SKILL.md").unlink()
        (self.source / "beta" / "__pycache__").mkdir()

        result = self.run_helper("unlink")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("unlinked stale alpha", result.stdout)
        self.assertIn("unlinked stale beta", result.stdout)
        self.assertFalse((self.target / "alpha").is_symlink())
        self.assertFalse((self.target / "beta").is_symlink())
        self.assertFalse(non_skill_link.is_symlink())
        self.assertTrue(readme_link.is_symlink())
        self.assertEqual(readme_link.resolve(), (self.source / "README.md").resolve())

    def test_unlink_keeps_a_colliding_user_skill_and_removes_owned_links(self):
        linked = self.run_helper("link")
        self.assertEqual(linked.returncode, 0, linked.stderr)
        gamma = self.source / "gamma"
        gamma.mkdir()
        (gamma / "SKILL.md").write_text("---\ndescription: Added later.\n---\n", encoding="utf-8")
        user_skill = self.target / "gamma"
        user_skill.mkdir()
        marker = user_skill / "SKILL.md"
        marker.write_text("user\n", encoding="utf-8")

        result = self.run_helper("unlink")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("conflict gamma", result.stdout)
        self.assertFalse((self.target / "alpha").is_symlink())
        self.assertFalse((self.target / "beta").is_symlink())
        self.assertEqual(marker.read_text(encoding="utf-8"), "user\n")

    def test_exclude_flag_skips_skills_on_link_status_and_unlink(self):
        gamma = self.source / "gamma"
        gamma.mkdir()
        (gamma / "SKILL.md").write_text("---\ndescription: Third.\n---\n", encoding="utf-8")
        # A colliding folder on an excluded skill must not abort linking the rest.
        self.target.mkdir(parents=True)
        (self.target / "alpha").mkdir()

        linked = self.run_helper("link", "--exclude", "alpha", "--exclude", "beta,")
        self.assertEqual(linked.returncode, 0, linked.stderr)
        self.assertIn("excluded alpha", linked.stdout)
        self.assertIn("excluded beta", linked.stdout)
        self.assertIn("linked gamma", linked.stdout)
        self.assertFalse((self.target / "alpha").is_symlink())
        self.assertFalse((self.target / "beta").exists())
        self.assertTrue((self.target / "gamma").is_symlink())

        checked = self.run_helper("status", "--exclude", "alpha,beta")
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertIn("excluded alpha", checked.stdout)
        self.assertIn("excluded beta", checked.stdout)
        self.assertIn("linked gamma", checked.stdout)

        # Excluding an already-linked skill during unlink must keep it and not treat it as stale.
        unlinked = self.run_helper("unlink", "--exclude", "gamma")
        self.assertEqual(unlinked.returncode, 0, unlinked.stderr)
        self.assertIn("excluded gamma", unlinked.stdout)
        self.assertTrue((self.target / "gamma").is_symlink())

    def test_default_and_explicit_exclude_files(self):
        self.config_dir.mkdir(parents=True)
        (self.config_dir / "agy-exclude.txt").write_text(
            "# comment\n\nalpha # inline comment\n",
            encoding="utf-8",
        )

        linked = self.run_helper("link")
        self.assertEqual(linked.returncode, 0, linked.stderr)
        self.assertIn("excluded alpha", linked.stdout)
        self.assertFalse((self.target / "alpha").exists())
        self.assertTrue((self.target / "beta").is_symlink())

        # Explicit --exclude-file overrides the default file.
        override = self.root / "override.txt"
        override.write_text("beta\n", encoding="utf-8")
        second = self.run_helper("link", "--exclude-file", str(override))
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertTrue((self.target / "alpha").is_symlink())
        self.assertIn("excluded beta", second.stdout)
        # Existing symlink on a newly excluded skill is left alone.
        self.assertTrue((self.target / "beta").is_symlink())

        missing = self.run_helper("link", "--exclude-file", str(self.root / "missing.txt"))
        self.assertNotEqual(missing.returncode, 0)


if __name__ == "__main__":
    unittest.main()
