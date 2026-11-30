import json, tempfile, unittest

from specstory_split import Refused
from specstory_split import transcript as T
from tests.fixtures import make_env, make_session, new_sid, dumps


class TranscriptTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = make_env(tmp.name)
        self.sid = new_sid()
        self.path = make_session(self.env, self.sid, [100, 100, 100], {"abc123def": 2})

    def load(self):
        return T.load(self.path)

    def rewrite(self, records):
        self.path.write_text("".join(dumps(r) + "\n" for r in records))
        return self.load()

    def test_load_keeps_bytes(self):
        t = self.load()
        self.assertEqual(b"\n".join(t.lines) + b"\n", self.path.read_bytes())
        self.assertEqual((t.sid, len(t.records)), (self.sid, len(t.lines)))
        self.assertEqual(T.versions(t), {"2.1.332"})

    def _refused_without_content(self, extra: bytes, needle):
        n = len(self.load().lines) + 1
        self.path.write_bytes(self.path.read_bytes() + extra)
        with self.assertRaisesRegex(Refused, f"line {n}.*{needle}") as c:
            self.load()
        self.assertNotIn("SECRET", str(c.exception))

    def test_partial_last_line_refused(self):
        self._refused_without_content(b'{"type":"user","x":"SECRET', "newline")

    def test_invalid_json_refused(self):
        self._refused_without_content(b'{"x":"SECRET"\n', "JSON")

    def test_non_object_refused(self):
        self._refused_without_content(b'["SECRET"]\n', "JSON")

    def test_empty_file_refused(self):
        self.path.write_bytes(b"")
        with self.assertRaises(Refused):
            self.load()

    def test_mixed_session_ids_refused(self):
        self._refused_without_content(b'{"sessionId":"other","x":"SECRET"}\n', "session")

    def test_boundaries_skip_index_zero(self):
        t = self.load()
        b = T.boundaries(t)
        self.assertEqual(len(b), 2)
        t2 = self.rewrite(t.records[b[0]:])  # a part from an earlier split
        self.assertEqual(len(T.boundaries(t2)), 1)
        self.assertNotIn(0, T.boundaries(t2))

    def test_clean_boundary_has_no_problem_and_own_links_allowed(self):
        t = self.load()
        for i in T.boundaries(t):
            self.assertIsNone(T.cut_problem(t, i))

    def test_split_tool_pair_blocks(self):
        t = self.load()
        i = T.boundaries(t)[0]
        early = next(r for r in t.records[:i] if r["type"] == "assistant")
        late = {"type": "user", "sessionId": self.sid, "message": {"content": [
            {"type": "tool_result", "tool_use_id": early["message"]["content"][0]["id"], "content": ""}]}}
        t = self.rewrite(t.records + [late])
        self.assertIn("tool", T.cut_problem(t, i))

    def test_back_reference_blocks(self):
        t = self.load()
        i = T.boundaries(t)[0]
        old = next(r["uuid"] for r in t.records[:i] if "uuid" in r)
        for extra in ({"parentUuid": old}, {"a": {"b": [{"c": old}]}}):
            t2 = self.rewrite(t.records + [{"type": "x", "sessionId": self.sid, **extra}])
            self.assertIn("refers back", T.cut_problem(t2, i))
        recs = [dict(r) for r in t.records]
        recs[i]["other"] = old  # not one of the boundary's own allowed links
        self.assertIn("refers back", T.cut_problem(self.rewrite(recs), i))

    def test_uuid_bytes(self):
        t = self.load()
        want = sum(len(l) + 1 for l, r in zip(t.lines, t.records) if "uuid" in r)
        self.assertEqual(T.uuid_bytes(t.lines, t.records), want)

    def test_owner_line(self):
        t = self.load()
        self.assertGreater(T.owner_line(t, "abc123def"), T.boundaries(t)[1])
        with self.assertRaisesRegex(Refused, "zzz999"):
            T.owner_line(t, "zzz999")
