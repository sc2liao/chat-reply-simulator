import unittest

import _path  # noqa: F401
from chatsim.clean import assign_seq, redact_messages
from chatsim.dataset import Person, build_exchanges
from chatsim.importers.line_pc import LinePcImporter
from chatsim.llm import OllamaClient, OllamaError
from chatsim.prompts import LANG_OTHER, LANG_ZH_HANT, labels
from chatsim.retrieve import ExamplePicker
from chatsim.simulate import (
    BubbleStream,
    LiveTurn,
    Simulator,
    build_messages,
    clean_bubble,
    examples_block,
    run_chat,
    split_bubbles,
)
from samples import ME, OTHER, synthetic_line_pc
from stub_ollama import StubOllama


def person():
    msgs = assign_seq(redact_messages(LinePcImporter().parse(synthetic_line_pc()).messages)[0])
    return Person(pid="x", meta={"me_name": ME, "participants": [ME, OTHER]}, messages=msgs)


class PromptTests(unittest.TestCase):
    def setUp(self):
        self.p = person()
        self.examples = build_exchanges(self.p.messages, ME, OTHER, OTHER)[:2]

    def test_messages_alternate_and_carry_the_examples(self):
        transcript = [LiveTurn("them", ["先說"]), LiveTurn("me", ["在嗎"]), LiveTurn("me", ["晚餐？"])]
        msgs = build_messages(self.p, "them", transcript, self.examples, LANG_ZH_HANT)
        self.assertEqual([m["role"] for m in msgs], ["system", "user"])      # leading "them" dropped
        self.assertEqual(msgs[1]["content"], "在嗎\n晚餐？")
        self.assertIn("繁體中文", msgs[0]["content"])
        self.assertIn("例 1", msgs[0]["content"])
        self.assertIn("對方：", msgs[0]["content"])

    def test_live_turns_limit_and_mode_me(self):
        transcript = [LiveTurn("me" if i % 2 else "them", [f"t{i}"]) for i in range(20)]
        msgs = build_messages(self.p, "me", transcript, [], LANG_OTHER, live_turns=4)
        self.assertEqual([m["content"] for m in msgs[1:]], ["t16", "t17", "t18", "t19"])
        self.assertEqual(msgs[-1]["role"], "assistant")                      # "me" turns are the assistant now
        self.assertNotIn("Example", msgs[0]["content"])

    def test_examples_block(self):
        block = examples_block(self.examples, self.p, "them", LANG_ZH_HANT, context_turns=1)
        self.assertTrue(block.startswith("以下是過去真實對話的例子"))
        self.assertEqual(block.count("\n\n例 "), 2)
        en = examples_block(self.examples, self.p, "me", LANG_OTHER, context_turns=1)
        self.assertIn('imitate the replies of "Me"', en)


class ReplyCleaningTests(unittest.TestCase):
    def test_clean_bubble(self):
        self.assertEqual(clean_bubble("對方：好啊", LANG_ZH_HANT), "好啊")
        self.assertEqual(clean_bubble("Them: ok", LANG_OTHER), "ok")
        self.assertEqual(clean_bubble("「沒问题」", LANG_ZH_HANT), "沒問題")        # quotes off, Simplified repaired
        self.assertEqual(clean_bubble("没问题", LANG_OTHER), "没问题")              # only for Traditional chats

    def test_split_bubbles(self):
        text = "<think>x</think>\n好啊\n\n  你呢？ \n" + "\n".join(str(i) for i in range(10))
        self.assertEqual(split_bubbles(text, LANG_ZH_HANT), ["好啊", "你呢？", "0", "1", "2"])

    def test_bubble_stream(self):
        got = []
        s = BubbleStream(LANG_ZH_HANT, got.append)
        for piece in ("<thi", "nk>\n</think>\n好", "啊\n你", "呢？"):
            s.feed(piece)
        self.assertEqual(got, ["好啊"])
        self.assertEqual(s.finish(), ["好啊", "你呢？"])


class SimulatorTests(unittest.TestCase):
    def setUp(self):
        self.stub = StubOllama().__enter__()
        self.client = OllamaClient(self.stub.url, timeout=10)
        self.p = person()
        lab = labels(LANG_ZH_HANT)

        def factory(role):
            return ExamplePicker(self.p, build_exchanges(self.p.messages, ME, OTHER, self.p.name_of(role)), lab)
        self.sim = Simulator(self.p, self.client, "stub-chat:1b", picker_factory=factory, examples=3)

    def tearDown(self):
        self.stub.__exit__(None, None, None)

    def test_reply_with_examples(self):
        bubbles, result = self.sim.reply([LiveTurn("me", ["晚餐要吃什麼？"])], "them")
        self.assertEqual(bubbles, ["好啊～", "你呢？"])
        body = self.stub.chat_bodies()[-1]
        self.assertEqual(body["messages"][0]["content"].count("\n\n例 "), 3)
        self.assertEqual(body["messages"][-1], {"role": "user", "content": "晚餐要吃什麼？"})
        self.assertEqual(body["options"]["num_predict"], 120)

    def test_streamed_reply(self):
        got = []
        bubbles, _ = self.sim.reply([LiveTurn("me", ["在嗎"])], "them", on_bubble=got.append)
        self.assertEqual(got, ["好啊～", "你呢？"])
        self.assertEqual(bubbles, got)

    def chat(self, lines, sim=None):
        feed = iter(lines)
        out = []

        def fake_input(prompt):
            out.append(prompt)
            return next(feed)            # StopIteration ends the list: turn it into EOF below
        def safe_input(prompt):
            try:
                return fake_input(prompt)
            except StopIteration:
                raise EOFError from None
        code = run_chat(sim or self.sim, "them", input_fn=safe_input, print_fn=out.append)
        return code, out

    def test_chat_loop(self):
        code, out = self.chat(["在嗎", "/regen", "/mode", "他說晚餐吃麵", "/timing", "/clear", "/regen", "/bogus", "/help"])
        self.assertEqual(code, 0)
        self.assertEqual(out.count("them> 好啊～"), 2)                     # first reply + /regen
        self.assertIn("me (suggestion)> 你呢？", out)
        self.assertIn("they wrote> ", out)                                # prompt in "suggest my reply" mode
        self.assertIn("nothing to answer yet", out)
        self.assertTrue(any(o.startswith("unknown command") for o in out))
        bodies = self.stub.chat_bodies()
        self.assertEqual(len(bodies), 3)
        self.assertEqual(bodies[1]["messages"][1:], bodies[0]["messages"][1:])   # /regen asks the same again
        last = bodies[2]["messages"]
        self.assertEqual(last[-1]["role"], "user")                       # in mode me, their text is the user
        self.assertTrue(last[-1]["content"].endswith("好啊～\n你呢？\n他說晚餐吃麵"))   # their turns in a row are joined

    def test_chat_survives_ollama_errors(self):
        class DownClient:
            def chat(self, *args, **kwargs):
                raise OllamaError("Ollama does not answer at http://127.0.0.1:1.")
        sim = Simulator(self.p, DownClient(), "stub-chat:1b", examples=0)
        code, out = self.chat(["在嗎", "/quit"], sim=sim)
        self.assertEqual(code, 0)
        self.assertTrue(any(o.startswith("error: Ollama does not answer") for o in out))


if __name__ == "__main__":
    unittest.main()
