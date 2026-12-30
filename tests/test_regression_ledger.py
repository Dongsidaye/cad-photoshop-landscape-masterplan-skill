"""Check that every registered regression points to executable property methods."""
from __future__ import annotations

import importlib
import json
import re
import unittest
from collections import Counter
from pathlib import Path


TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
REVIEW = "references/adversarial-review.md"
REQUIRED_TEXT = ("title", "trigger", "impact", "cause", "mitigation", "invariant", "counterexample", "limit")
TEST_REFERENCE = re.compile(r"(test_[A-Za-z0-9_]+)\.([A-Za-z][A-Za-z0-9_]*)\.(test_[A-Za-z0-9_]+)")


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Duplicate JSON key {key!r}")
        obj[key] = value
    return obj


class RegressionLedger(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ledger = json.loads((TESTS / "regressions.json").read_text(encoding="utf-8"),
                            object_pairs_hook=unique_keys)
        if ledger["schema_version"] != 1:
            raise ValueError("Unknown regression ledger schema")
        cls.entries = ledger["entries"]

    def test_every_audit_heading_has_one_entry(self):
        headings = re.findall(r"^## (.+)$", (ROOT / REVIEW).read_text(encoding="utf-8"), re.M)
        headings = [heading.strip() for heading in headings]
        numbered = Counter(int(heading.split(".")[0]) for heading in headings
                           if re.match(r"^\d+\.", heading))
        self.assertEqual([numbered[number] for number in range(1, 25)], [1] * 24)
        registered = Counter(entry["audit_heading"] for entry in self.entries if "audit_heading" in entry)
        self.assertEqual(registered, Counter(headings))

    def test_entries_have_unique_ids_and_executable_generated_checks(self):
        ids = [entry["id"] for entry in self.entries]
        self.assertEqual(len(set(ids)), len(ids))
        for entry in self.entries:
            with self.subTest(entry=entry["id"]):
                self.assertRegex(entry["id"], r"^[a-z][a-z0-9-]*$")
                for key in REQUIRED_TEXT:
                    self.assertIsInstance(entry[key], str)
                    self.assertTrue(entry[key].strip(), key)
                self.assertIn(entry["status"], {"fixed", "mitigated", "open"})
                self.assertIn(entry["scope"], {"data", "host-simulation", "mixed"})
                self.assertIsInstance(entry["sources"], list)
                self.assertTrue(entry["sources"])
                if "audit_heading" in entry:
                    self.assertIn(REVIEW, entry["sources"])
                for source in entry["sources"]:
                    if not re.fullmatch(r"git:[0-9a-f]{7,40}|worktree", source):
                        local = (ROOT / source).resolve()
                        self.assertTrue(local.is_relative_to(ROOT) and local.is_file(), source)
                self.assertIsInstance(entry["properties"], list)
                self.assertTrue(entry["properties"])
                self.assertEqual(len(set(entry["properties"])), len(entry["properties"]))
                for reference in entry["properties"]:
                    method = self.load_method(reference)
                    self.assertTrue(getattr(method, "is_hypothesis_test", False), reference)
                for proof in entry.get("proofs", []):
                    self.load_method(proof["test"])
                    self.assertTrue(proof["scope"].strip())

    def test_every_generated_contract_is_indexed(self):
        """Prevent unregistered properties and stale references in either direction."""
        registered = {p for row in self.entries for p in row['properties']}
        actual = set()
        for path in TESTS.glob('test_*.py'):
            module = importlib.import_module(path.stem)
            for name, cls in vars(module).items():
                if (not isinstance(cls, type) or not issubclass(cls, unittest.TestCase)
                        or cls.__module__ != module.__name__):
                    continue
                for method in unittest.defaultTestLoader.getTestCaseNames(cls):
                    if getattr(getattr(cls, method), 'is_hypothesis_test', False):
                        actual.add(f'{path.stem}.{name}.{method}')
        self.assertEqual(actual, registered)

    def load_method(self, reference):
        match = TEST_REFERENCE.fullmatch(reference)
        self.assertIsNotNone(match, reference)
        module_name, class_name, method_name = match.groups()
        path = TESTS / f"{module_name}.py"
        self.assertTrue(path.is_file(), reference)
        module = importlib.import_module(module_name)
        self.assertEqual(Path(module.__file__).resolve(), path.resolve(), reference)
        case = getattr(module, class_name)
        self.assertTrue(issubclass(case, unittest.TestCase), reference)
        self.assertIn(method_name, unittest.defaultTestLoader.getTestCaseNames(case), reference)
        return getattr(case, method_name)
