import unittest

import _path  # noqa: F401
from chatsim.clean import assign_seq, redact_messages
from chatsim.dataset import (
    Person,
    bubble_text,
    build_exchanges,
    split_cutoff,
    time_split,
    to_chat,
    turn_text,
)
from chatsim.importers.line_pc import LinePcImporter
from chatsim.models import Exchange, Message, Turn
from chatsim.prompts import LANG_OTHER, LANG_ZH_HANT, detect_language, examples_intro, system_prompt
from samples import ME, OTHER, SAMPLE_LINE_PC, synthetic_line_pc


def parsed(text):
    return assign_seq(redact_messages(LinePcImporter().parse(text).messages)[0])


def turn(sender, *texts, hhmm="10:00"):
    return Turn(sender=sender, parts=[Message(f"2026-01-05T{hhmm}", sender, t) for t in texts])


class ExchangeAndSplitTests(unittest.TestCase):
    def setUp(self):
        self.msgs = parsed(synthetic_line_pc())

    def test_build_exchanges(self):
        them = build_exchanges(self.msgs, ME, OTHER, OTHER)
        me = build_exchanges(self.msgs, ME, OTHER, ME)
        self.assertGreater(len(them), 30)
        self.assertTrue(all(e.reply.sender == OTHER and e.context[-1].sender == ME for e in them))
        self.assertTrue(all(e.reply.sender == ME for e in me))
        with self.assertRaises(ValueError):
            build_exchanges(self.msgs, ME, OTHER, "nobody")

    def test_every_test_reply_is_later_than_every_train_reply(self):
        exchanges = build_exchanges(self.msgs, ME, OTHER, OTHER)
        train, test = time_split(exchanges, 0.2)
        self.assertEqual(len(train) + len(test), len(exchanges))
        self.assertGreater(len(test), 0)
        self.assertLess(max(e.reply.start for e in train), min(e.reply.start for e in test))
        self.assertEqual(time_split(exchanges, 0.2), (train, test))          # deterministic

    def test_replies_in_the_cutoff_minute_stay_together(self):
        def ex(hhmm):
            return Exchange(context=[turn(ME, "q", hhmm=hhmm)], reply=turn(OTHER, "a", hhmm=hhmm))
        exchanges = [ex("10:00"), ex("10:01"), ex("10:02"), ex("10:02")]
        self.assertEqual(split_cutoff(exchanges, 0.25), "2026-01-05T10:02")
        train, test = time_split(exchanges, 0.25)                           # 1 asked for, 2 in that minute
        self.assertEqual((len(train), len(test)), (2, 2))

    def test_no_test_set_and_bad_fractions(self):
        exchanges = build_exchanges(self.msgs, ME, OTHER, OTHER)
        self.assertEqual(time_split(exchanges, 0.0), (exchanges, []))
        for bad in (-0.1, 1.0, 2):
            with self.assertRaises(ValueError):
                time_split(exchanges, bad)


class ChatRecordTests(unittest.TestCase):
    def test_bubbles_and_lines(self):
        self.assertEqual(bubble_text("第一行\n第二行\n\n第四行"), "第一行 第二行 第四行")
        t = Turn(sender=OTHER, parts=[Message("2026-01-05T10:00", OTHER, "好"),
                                      Message("2026-01-05T10:00", OTHER, "Stickers", kind="sticker"),
                                      Message("2026-01-05T10:01", OTHER, "a\nb")])
        self.assertEqual(turn_text(t), "好\n[sticker]\na b")

    def test_roles_alternate_and_start_with_the_user(self):
        ex = Exchange(
            context=[turn(OTHER, "先說"), turn(ME, "問一"), turn(ME, "問二"), turn(OTHER, "答"), turn(ME, "再問")],
            reply=turn(OTHER, "回覆一", "回覆二"),
        )
        chat = to_chat(ex, OTHER, "SYSTEM")["messages"]
        self.assertEqual([m["role"] for m in chat], ["system", "user", "assistant", "user", "assistant"])
        self.assertEqual(chat[1]["content"], "問一\n問二")                 # same side joined, leading "them" dropped
        self.assertEqual(chat[-1]["content"], "回覆一\n回覆二")             # the reply, one bubble per line
        me_chat = to_chat(ex, ME, "SYSTEM")["messages"]                     # the other direction
        self.assertEqual(me_chat[1], {"role": "user", "content": "先說"})

    def test_sample_chat_records(self):
        msgs = parsed(SAMPLE_LINE_PC)
        exchanges = build_exchanges(msgs, ME, OTHER, OTHER)
        chats = [to_chat(e, OTHER, system_prompt("them", LANG_ZH_HANT)) for e in exchanges]
        self.assertEqual(len(chats), 2)
        self.assertTrue(all(c["messages"][0]["role"] == "system" for c in chats))


class PromptTests(unittest.TestCase):
    def test_detect_language(self):
        self.assertEqual(detect_language(["這個我們明天再說", "好啊"]), LANG_ZH_HANT)
        self.assertEqual(detect_language(["这个我们明天再说"]), LANG_OTHER)            # Simplified
        self.assertEqual(detect_language(["see you tomorrow", "ok"]), LANG_OTHER)
        self.assertEqual(detect_language([]), LANG_OTHER)

    def test_prompts_exist_for_every_role_and_language(self):
        for lang in (LANG_ZH_HANT, LANG_OTHER):
            for role in ("them", "me"):
                self.assertTrue(system_prompt(role, lang))
                self.assertTrue(examples_intro(role, lang))
        self.assertIn("繁體中文", system_prompt("them", LANG_ZH_HANT))
        with self.assertRaises(ValueError):
            system_prompt("someone", LANG_OTHER)

    def test_person_roles(self):
        p = Person(pid="x", meta={"me_name": ME, "participants": [ME, OTHER]}, messages=parsed(SAMPLE_LINE_PC))
        self.assertEqual((p.me, p.other, p.name_of("them"), p.name_of("me")), (ME, OTHER, OTHER, ME))
        self.assertEqual((p.role_of(ME), p.role_of(OTHER)), ("me", "them"))
        self.assertEqual(p.language(), LANG_ZH_HANT)


if __name__ == "__main__":
    unittest.main()
