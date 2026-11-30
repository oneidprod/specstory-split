import tempfile, unittest

from specstory_split import Refused, planner, transcript
from specstory_split.config import Config
from tests.fixtures import make_env, make_session, new_sid, dumps

MB = 1_000_000
UNIT = 100_000  # content bytes per "MB", large enough to dwarf record overhead


class PlannerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = make_env(tmp.name)

    def session(self, sizes, subagents=None):
        path = make_session(self.env, new_sid(), [s * UNIT for s in sizes], subagents)
        return transcript.load(path)

    def plan(self, t, sizes, subs=None, total=None):
        return planner.plan_cuts(t, subs or {}, total or sum(sizes) * MB, Config())

    def part_sizes(self, t, cuts, total):
        edges = [0, *cuts, len(t.lines)]
        weights = [transcript.uuid_bytes(t.lines[a:b], t.records[a:b]) for a, b in zip(edges, edges[1:])]
        return [total * w / sum(weights) for w in weights]

    def test_two_even_parts(self):
        sizes = [8, 4, 4, 8]
        t = self.session(sizes)
        self.assertEqual(self.plan(t, sizes), [transcript.boundaries(t)[1]])

    def test_three_parts_each_under_warn(self):
        sizes = [7, 7, 7, 7, 7]
        t = self.session(sizes)
        cuts = self.plan(t, sizes)
        self.assertEqual(len(cuts), 2)
        self.assertTrue(all(p < 16 * MB for p in self.part_sizes(t, cuts, 35 * MB)))

    def test_falls_back_to_split_line(self):
        t = self.session([17, 5])
        self.assertEqual(self.plan(t, [17, 5]), transcript.boundaries(t))

    def test_no_safe_size_refused(self):
        for sizes in ([20, 5], [25]):
            with self.assertRaisesRegex(Refused, "MB"):
                self.plan(self.session(sizes), sizes)

    def test_unsafe_boundary_not_chosen(self):
        sizes = [8, 4, 4, 8]
        t = self.session(sizes)
        b = transcript.boundaries(t)
        old = next(r["uuid"] for r in t.records[:b[1]][::-1] if "uuid" in r)
        t.records[b[1] + 1]["extra"] = old
        # without b[1], two parts would be 16+ MB, over the warn line, so it takes three
        self.assertEqual(self.plan(t, sizes), [b[0], b[2]])

    def test_subagent_weight_moves_the_cut(self):
        sizes = [8, 4, 4, 8]
        t = self.session(sizes, {"abc123def": 0})
        b = transcript.boundaries(t)
        self.assertEqual(self.plan(t, sizes), [b[1]])
        weight = {"abc123def": 6 * UNIT}
        self.assertEqual(self.plan(t, sizes, weight, total=30 * MB)[0], b[0])

    def test_resplit_of_a_later_part(self):
        t = self.session([5, 10, 10])
        first = transcript.boundaries(t)[0]
        part = transcript.Transcript(t.sid, t.lines[first:], t.records[first:])
        cuts = planner.plan_cuts(part, {}, 20 * MB, Config())
        self.assertEqual(cuts, transcript.boundaries(part))
        self.assertNotIn(0, cuts)
