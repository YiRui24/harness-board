import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from scripts import check_agent_setup as audit


class OfflineCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def run_check(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = audit.main(list(map(str, args)))
        for stream in (out, err):
            self.assertNotIn(str(self.root), stream.getvalue())
            self.assertNotIn("fixture_marker", stream.getvalue())
        return status, json.loads(out.getvalue()) if out.getvalue() else None

    def test_skill_collision_and_missing_metadata(self):
        src = "---\nname: fixture_marker\ndescription: |\n  Test\n---\n"
        first = self.write("one/SKILL.md", src)
        second = self.write("two/SKILL.md", src)
        other = self.write("three/SKILL.md", "# No header")
        code, data = self.run_check("--skill", first.parent, "--skill", second.parent,
                                    "--skill", other.parent)
        self.assertEqual(code, 1)
        self.assertEqual([s["state"] for s in data["skills"]],
                         ["shared-name", "shared-name", "missing-header"])
        self.assertEqual([s["names_lost"] for s in data["skills"]], [0, 0, 0])
        self.assertEqual(first.read_text(encoding="utf-8"), src)
        code, data = self.run_check("--skill", first.parent)
        self.assertEqual((code, data["skills"][0]["names_lost"]), (0, 1))

    def test_broken_link(self):
        link = self.root / "broken"
        try:
            link.symlink_to(self.root / "absent", target_is_directory=True)
        except OSError:
            self.skipTest("symlinks unavailable")
        self.assertEqual(self.run_check("--skill", link)[1]["skills"][0]["state"], "broken-link")

    def test_separate_hosts_and_disabled_entries(self):
        a = self.write("a.toml", '[mcp_servers.fixture_marker]\ncommand="fixture_marker"\n'
                       '[mcp_servers.off]\nenabled=false\n')
        b = self.write("b.json", '{"mcpServers":{"fixture_marker":{"disabled":true}}}')
        before = [p.read_bytes() for p in (a, b)]
        code, data = self.run_check("--mcp", a, "--mcp", b)
        self.assertEqual(code, 0)
        self.assertEqual([[(r["before"], r["after"]) for r in group]
                          for group in data["mcp"]], [[(1, 0), (1, 1)], [(0, 0)]])
        self.assertEqual([p.read_bytes() for p in (a, b)], before)

    def test_invalid_input_does_not_echo_config(self):
        for text in ('{"fixture_marker":', '{"mcpServers":{"s":{"enabled":"fixture_marker"}}}',
                     '{"mcpServers":{},"mcpServers":{"fixture_marker":{}}}',
                     '{"mcpServers":{"fixture_marker":{"enabled":true,"disabled":true}}}'):
            p = self.write("fixture_marker.json", text)
            self.assertEqual(self.run_check("--mcp", p), (2, None))

    def test_rules_count_distinct_lines(self):
        a = self.write("a.md", "fixture_marker fixture_marker\n")
        b = self.write("b.md", "# Header\nfixture_marker\n")
        code, data = self.run_check("--rules", a, "--rules", b,
                                    "--require", "fixture_marker", "--require", "absent")
        self.assertEqual(code, 1)
        self.assertEqual(data["rules"][0]["locations"], [[1, 1], [2, 2]])
        self.assertEqual(data["rules"][0]["matches_after_one_removal"], 1)
        self.assertEqual(data["rules"][1]["matches_before"], 0)
