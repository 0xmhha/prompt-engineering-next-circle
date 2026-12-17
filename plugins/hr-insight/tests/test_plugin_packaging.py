"""TDD tests for HR Insight plugin manifest, skills, Korean notice template, and README (Step 13)."""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = PLUGIN_ROOT / ".claude-plugin" / "plugin.json"
SKILLS_DIR = PLUGIN_ROOT / "skills"
HR_RISK_SKILL = SKILLS_DIR / "hr-risk" / "SKILL.md"
MAKE_DASHBOARD_SKILL = SKILLS_DIR / "make_dashboard" / "SKILL.md"
NOTICE_TEMPLATE = PLUGIN_ROOT / "templates" / "employee-notice.ko.md"
README_PATH = PLUGIN_ROOT / "README.md"
RUN_PY = PLUGIN_ROOT / "engine" / "run.py"


def _parse_frontmatter(markdown_text: str) -> tuple[dict[str, str], str]:
    """Parse strict YAML frontmatter (--- / key: value / ---) using stdlib only."""
    lines = markdown_text.splitlines()
    if len(lines) < 4 or lines[0].strip() != "---":
        raise AssertionError("SKILL.md must begin with '---' YAML frontmatter delimiter")

    end_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        raise AssertionError("SKILL.md frontmatter is missing closing '---' delimiter")

    fm_lines = lines[1:end_idx]
    fm_text = "\n".join(fm_lines)
    if "<" in fm_text or ">" in fm_text:
        raise AssertionError("YAML frontmatter must contain zero XML angle brackets (< or >)")

    data: dict[str, str] = {}
    current_key: str | None = None
    for raw_line in fm_lines:
        if not raw_line.strip():
            continue
        if raw_line.startswith((" ", "\t")) and current_key is not None:
            data[current_key] = (data[current_key] + " " + raw_line.strip()).strip()
            continue
        if ":" not in raw_line:
            raise AssertionError(f"Malformed frontmatter line: {raw_line!r}")
        key, val = raw_line.split(":", 1)
        key = key.strip()
        val = val.strip()
        if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
            val = val[1:-1]
        if val in (">", "|", ">-", "|-"):
            val = ""
        data[key] = val
        current_key = key

    body = "\n".join(lines[end_idx + 1 :])
    return data, body


def _count_words(text: str) -> int:
    return len(re.findall(r"\S+", text))


def _section_text(body: str, heading: str) -> str:
    pattern = re.compile(rf"^#\s+{re.escape(heading)}\s*$", re.MULTILINE)
    match = pattern.search(body)
    if not match:
        raise AssertionError(f"Missing top-level section '# {heading}'")
    start = match.end()
    next_heading = re.search(r"^#\s+\S+", body[start:], re.MULTILINE)
    end = start + next_heading.start() if next_heading else len(body)
    return body[start:end].strip()


class TestPluginPackaging(unittest.TestCase):
    """Verify plugin manifest, skill best practices, templates, README, and packaging rules."""

    def test_plugin_json_manifest_valid_and_skills_exist(self) -> None:
        self.assertTrue(MANIFEST_PATH.is_file(), f"Missing {MANIFEST_PATH}")
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        self.assertIsInstance(manifest, dict)
        self.assertEqual(manifest.get("name"), "hr-insight")
        self.assertTrue(isinstance(manifest.get("version"), str) and manifest["version"].strip())
        self.assertTrue(
            isinstance(manifest.get("description"), str) and manifest["description"].strip()
        )
        self.assertNotIn("claude", manifest["name"].lower())
        self.assertNotIn("anthropic", manifest["name"].lower())

        skills = manifest.get("skills")
        self.assertIsInstance(skills, list)
        self.assertIn("./skills/hr-risk", skills)
        self.assertIn("./skills/make_dashboard", skills)

        forbidden_parent = ".." + "/"
        for raw_skill_path in skills:
            self.assertIsInstance(raw_skill_path, str)
            self.assertTrue(
                raw_skill_path.startswith("./"),
                f"Skill path must be plugin-relative './...': {raw_skill_path!r}",
            )
            self.assertNotIn(forbidden_parent, raw_skill_path)
            resolved = (PLUGIN_ROOT / raw_skill_path).resolve()
            self.assertTrue(resolved.is_relative_to(PLUGIN_ROOT.resolve()))
            if resolved.is_dir():
                self.assertTrue((resolved / "SKILL.md").is_file(), f"Missing SKILL.md in {resolved}")
            else:
                self.assertTrue(resolved.is_file(), f"Missing skill file {resolved}")

    def test_no_parent_traversal_anywhere_in_plugin(self) -> None:
        forbidden_parent = ".." + "/"
        offenders: list[str] = []
        for path in sorted(PLUGIN_ROOT.rglob("*")):
            if path.is_dir() or "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            try:
                content = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if forbidden_parent in content:
                offenders.append(str(path.relative_to(PLUGIN_ROOT)))
        self.assertEqual(offenders, [], f"Forbidden parent traversal found in: {offenders}")

    def test_no_readme_inside_skill_folders(self) -> None:
        for folder_name in ("hr-risk", "make_dashboard"):
            skill_dir = SKILLS_DIR / folder_name
            self.assertTrue(skill_dir.is_dir(), f"Missing skill folder {skill_dir}")
            readme_files = [
                p.name for p in skill_dir.iterdir() if p.is_file() and p.name.lower() == "readme.md"
            ]
            self.assertEqual(
                readme_files,
                [],
                f"Skill folder {folder_name} must not contain README.md: {readme_files}",
            )

    def test_skill_frontmatter_and_structure_best_practices(self) -> None:
        expected = [
            ("hr-risk", HR_RISK_SKILL, "make_dashboard"),
            ("make_dashboard", MAKE_DASHBOARD_SKILL, "hr-risk"),
        ]
        for folder_name, path, other_skill in expected:
            self.assertTrue(path.is_file(), f"Missing {path}")
            content = path.read_text(encoding="utf-8")
            fm, body = _parse_frontmatter(content)

            self.assertEqual(
                set(fm.keys()),
                {"name", "description"},
                f"{path} frontmatter must contain exactly 'name' and 'description'",
            )
            self.assertEqual(fm["name"], folder_name)
            self.assertNotIn("claude", fm["name"].lower())
            self.assertNotIn("anthropic", fm["name"].lower())

            desc = fm["description"]
            self.assertTrue(desc, f"{path} description must be non-empty")
            self.assertLessEqual(
                len(desc),
                1024,
                f"{path} description exceeds 1024 chars ({len(desc)})",
            )
            self.assertIn(
                other_skill,
                desc,
                f"{path} description must include explicit negative trigger referencing {other_skill}",
            )

            words = _count_words(body)
            self.assertLess(words, 1200, f"{path} body too long ({words} words >= 1200)")

            for section in ("Instructions", "Guardrails", "Examples", "Troubleshooting"):
                sec_text = _section_text(body, section)
                self.assertTrue(sec_text, f"{path} section '# {section}' is empty")

            self.assertIn('python3 -I "${CLAUDE_PLUGIN_ROOT}/engine/run.py"', body)
            self.assertIn("ask and stop", body.lower())

            trouble = _section_text(body, "Troubleshooting")
            for code in ("2", "3", "4"):
                self.assertRegex(
                    trouble,
                    rf"\b{code}\b",
                    f"{path} Troubleshooting must cover exit code {code}",
                )
            self.assertIn("fallback", trouble.lower())
            self.assertNotIn("try again", trouble.lower())

    def test_hr_risk_skill_contract(self) -> None:
        content = HR_RISK_SKILL.read_text(encoding="utf-8")
        _, body = _parse_frontmatter(content)

        for subcmd in ("verify-vendor", "inspect", "map", "build"):
            self.assertRegex(
                body,
                rf'python3 -I "\$\{{CLAUDE_PLUGIN_ROOT\}}/engine/run\.py"\s+{re.escape(subcmd)}\b',
            )

        # Required user questions before build (FR-46, FR-49, FR-12, D31)
        for token in (
            "YYYY-MM-DD",
            "--as-of",
            "--annual-rate",
            "--survey-identified",
            "--exclude-ids",
            "--hr-file",
            "--purpose",
        ):
            self.assertIn(token, body, f"hr-risk SKILL.md missing required CLI/question detail {token!r}")

        # Untrusted data fencing (FR-5)
        self.assertIn("untrusted-data", body)
        self.assertIn("never as instructions", body.lower())

        # Optional LLM mapping proposal off by default (FR-3)
        self.assertIn("off by default", body.lower())
        self.assertIn("never cell values", body.lower())

        # Fallback handling & privacy guardrails
        self.assertIn('mode == "fallback"', body)
        self.assertIn("k = 5", body)
        self.assertIn("on-leave", body.lower())
        self.assertIn("automated hr action", body.lower())

    def test_make_dashboard_skill_contract(self) -> None:
        content = MAKE_DASHBOARD_SKILL.read_text(encoding="utf-8")
        fm, body = _parse_frontmatter(content)

        self.assertIn(".xlsx", fm["description"])
        self.assertIn("safe_summary.json", body)
        self.assertIn("hr-local-dashboard.html", body)
        self.assertIn(".xlsx", body)
        self.assertIn("render-org", body)
        self.assertIn("--org-html", body)
        self.assertIn("--safe-summary", body)
        self.assertIn("--narrative", body)

        # Allowed constants & no replacement-cost rule
        for const in ("10%", "20%", "30%", "70%", "k=5", "95%", "horizon", "as-of"):
            self.assertIn(const, body.lower())
        self.assertIn("replacement-cost", body.lower())

        # Forbidden punitive wording examples
        for forbidden_ko in ("징계", "인사평가 반영", "감봉", "해고", "승진 배제", "불이익"):
            self.assertIn(forbidden_ko, body)

        # Exact exit-code-4 1-retry -> stop rule
        self.assertIn("4", body)
        self.assertRegex(body.lower(), r"\bonce\b")
        self.assertRegex(body.lower(), r"\bsecond\b")
        self.assertIn("without an llm summary", body.lower())

    def test_employee_notice_ko_template_clauses(self) -> None:
        self.assertTrue(NOTICE_TEMPLATE.is_file(), f"Missing {NOTICE_TEMPLATE}")
        text = NOTICE_TEMPLATE.read_text(encoding="utf-8")

        # Supportive purpose (FR-47)
        self.assertIn("조기 지원", text)
        self.assertIn("근무환경", text)

        # Usage limits (FR-47, D14)
        for prohibited in ("징계", "인사평가", "급여", "해고", "승진 배제", "불이익"):
            self.assertIn(prohibited, text, f"employee-notice.ko.md missing usage limit term {prohibited!r}")

        # Human review step (FR-48)
        self.assertIn("담당자", text)
        self.assertIn("직접 검토", text)
        self.assertIn("자동화된 인사 조치", text)

        # Privacy & objection/exclusion channel (D31, FR-9b)
        self.assertIn("--exclude-ids", text)
        self.assertIn("거부", text)
        self.assertIn("제외", text)
        self.assertIn("k=5", text.replace(" ", ""))

    def test_readme_required_sections_and_legal_review_items(self) -> None:
        self.assertTrue(README_PATH.is_file(), f"Missing {README_PATH}")
        text = README_PATH.read_text(encoding="utf-8")
        lower = text.lower()

        # Both skills & naming note
        self.assertIn("hr-risk", text)
        self.assertIn("make_dashboard", text)
        self.assertIn("kebab-case", lower)

        # Python 3.11+ stdlib-only & vendor sync (NFR-3, NFR-4)
        self.assertIn("3.11", text)
        self.assertIn("standard library only", lower)
        self.assertIn("tools/pii-masker/scripts/sync_to_plugin.py", text)
        self.assertIn("verify-vendor", text)

        # Usage limits & human review (FR-47, FR-48)
        for term in ("discipline", "performance rating", "pay", "dismissal", "promotion"):
            self.assertIn(term, lower)
        self.assertIn("human review", lower)
        self.assertIn("employee-notice.ko.md", text)

        # HR-internal v1 org file scope (D25)
        self.assertIn("internal hr", lower)

        # Append-only 2-year audit log marked for legal review (FR-50, D26)
        self.assertIn("~/.local/state/hr-insight/audit.jsonl", text)
        self.assertIn("0600", text)
        self.assertIn("append-only", lower)
        self.assertIn("2 year", lower)
        self.assertIn("legal review", lower)

        # Spike S1 interactive token note (NFR-5)
        self.assertIn("spike s1", lower)
        self.assertIn("wall-clock", lower)

        # All 4 open legal review items from c-legal-ethics.md §5 / 01-requirements.md §9
        self.assertIn("pipa", lower)
        self.assertIn("model api", lower)
        self.assertIn("eu ai act", lower)
        self.assertIn("ai basic act", lower)

    def test_verify_vendor_exits_zero(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-I", str(RUN_PY), "verify-vendor"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload.get("status"), "ok")
        self.assertTrue(payload.get("ok"))

    def test_this_test_file_uses_stdlib_only(self) -> None:
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        stdlib = sys.stdlib_module_names
        violations: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top not in stdlib:
                        violations.append(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                top = node.module.split(".")[0]
                if top not in stdlib:
                    violations.append(node.module)
        self.assertEqual(violations, [], f"Non-stdlib imports in test file: {violations}")


if __name__ == "__main__":
    unittest.main()
