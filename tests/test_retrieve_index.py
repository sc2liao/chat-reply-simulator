import tempfile
import unittest
from pathlib import Path

import _path  # noqa: F401
from chatsim.clean import assign_seq, redact_messages
from chatsim.dataset import Person, build_exchanges, time_split
from chatsim.importers.line_pc import LinePcImporter
from chatsim.index import EmbeddingIndex, EmbeddingSearch, _dot, context_text, normalize, query_vector
from chatsim.llm import OllamaClient
from chatsim.models import Exchange, Message, Turn
from chatsim.prompts import labels
from chatsim.retrieve import ExamplePicker, LexicalSearch, render_dialog, select, tokens
from samples import ME, ME_LINES, OTHER, THEM_LINES, synthetic_line_pc
from stub_ollama import StubOllama

LAB = labels("zh-Hant")


def person():
    msgs = assign_seq(redact_messages(LinePcImporter().parse(synthetic_line_pc()).messages)[0])
    return Person(pid="x", meta={"me_name": ME, "participants": [ME, OTHER]}, messages=msgs)


def ex(context_text_, reply_text, hhmm):
    ts = f"2026-01-05T{hhmm}"
    return Exchange(context=[Turn(ME, [Message(ts, ME, context_text_)])], reply=Turn(OTHER, [Message(ts, OTHER, reply_text)]))


class LexicalTests(unittest.TestCase):
    def test_tokens(self):
        self.assertEqual(tokens("晚餐吃什麼 OK"), ["ok", "晚餐", "餐吃", "吃什", "什麼"])
        self.assertEqual(tokens("好"), ["好"])

    def test_similar_context_scores_highest(self):
        search = LexicalSearch(["晚餐要吃什麼？", "明天要上班嗎？", "外面下雨了耶"])
        scores = search.scores("今天晚餐吃什麼")
        self.assertEqual(scores.index(max(scores)), 0)
        self.assertEqual(search.scores("完全無關 xyz"), [0.0, 0.0, 0.0])

    def test_select_prefers_similar_and_skips_repeated_replies(self):
        exs = [ex("a", "好", "10:00"), ex("b", "好", "10:01"), ex("c", "不要", "10:02"), ex("d", "可以", "10:03")]
        picked = select(exs, [0.9, 0.8, 0.1, 0.0], k=2)
        self.assertEqual([e.reply.parts[0].text for e in picked], ["不要", "好"])    # most similar last
        recent = select(exs, [0.0] * 4, k=2)                                         # no overlap: newest ones
        self.assertEqual([e.context[0].parts[0].text for e in recent], ["c", "d"])
        self.assertEqual(select(exs, [1.0] * 4, k=0), [])

    def test_picker_respects_the_cutoff(self):
        p = person()
        exchanges = build_exchanges(p.messages, ME, OTHER, OTHER)
        train, test = time_split(exchanges, 0.2)
        picker = ExamplePicker(p, exchanges, LAB, before=test[0].reply.start)
        self.assertEqual(len(picker.exchanges), len(train))
        picked = picker.pick([("me", ["晚餐要吃什麼？"])], 5)
        self.assertEqual(len(picked), 5)
        self.assertTrue(all(e.reply.start < test[0].reply.start for e in picked))

    def test_render_dialog(self):
        self.assertEqual(render_dialog([("me", ["早", "在嗎"]), ("them", ["在"])], LAB), "我：早\n我：在嗎\n對方：在")


class VectorTests(unittest.TestCase):
    def test_query_vector_gives_the_same_scores(self):
        vec = [3.0, 4.0, 0.0, 1.5]
        q = query_vector(vec)
        self.assertIsInstance(q, list)                       # Python floats: converted once per search
        self.assertEqual(q, normalize(vec).tolist())
        for other in ([4.0, 3.0, 0.0, 0.0], [-1.0, 2.0, 5.0, 0.5]):
            stored = normalize(other)                        # as the index keeps it (float32 array)
            self.assertEqual(_dot(q, stored), _dot(normalize(vec), stored))


class IndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "index.sqlite"
        self.stub = StubOllama().__enter__()
        self.client = OllamaClient(self.stub.url, timeout=10)
        self.person = person()

    def tearDown(self):
        self.stub.__exit__(None, None, None)
        self.tmp.cleanup()

    def build(self, **kw):
        args = dict(roles=["them", "me"], labels=LAB)
        args.update(kw)
        return EmbeddingIndex(self.path).build(self.person, self.client, "stub-embed:1b", **args)

    def test_build_is_incremental(self):
        first = self.build()
        self.assertGreater(first["added"], 30)
        info = EmbeddingIndex(self.path).info()
        self.assertEqual((info["model"], info["dim"], info["query_turns"]), ("stub-embed:1b", 16, 2))
        self.assertEqual(sum(info["items"].values()), first["added"])
        calls = len([p for p, _ in self.stub.requests if p == "/api/embed"])
        second = self.build()
        self.assertEqual((second["added"], second["kept"], second["removed"]), (0, first["added"], 0))
        self.assertEqual(len([p for p, _ in self.stub.requests if p == "/api/embed"]), calls)   # nothing re-embedded

    def test_new_messages_are_added_and_settings_changes_rebuild(self):
        self.build(roles=["them"])
        self.person.messages.extend([Message("2026-04-01T20:00", ME, "新的問題？"),
                                     Message("2026-04-01T20:01", OTHER, "新的回答")])
        res = self.build(roles=["them"])
        self.assertEqual(res["added"], 1)
        res = self.build(roles=["them"], query_turns=3)
        self.assertEqual(res["rebuilt"], 1)
        self.assertEqual(EmbeddingIndex(self.path).info()["query_turns"], 3)

    def test_embedding_search_ranks_the_same_context_first(self):
        self.build()
        exchanges = build_exchanges(self.person.messages, ME, OTHER, OTHER)
        texts = [context_text(e, self.person, LAB, 2) for e in exchanges]
        search = EmbeddingSearch(EmbeddingIndex(self.path), self.client, "stub-embed:1b", "them", exchanges, texts)
        self.assertEqual(search.missing, 0)
        scores = search.scores(texts[7])
        self.assertAlmostEqual(max(scores), 1.0, places=4)
        self.assertAlmostEqual(scores[7], 1.0, places=4)

    def test_the_index_holds_no_message_text(self):
        self.build()
        data = self.path.read_bytes()
        for phrase in ME_LINES + THEM_LINES:
            self.assertNotIn(phrase.encode("utf-8"), data)


if __name__ == "__main__":
    unittest.main()
