"""Group chats (P8-4, D37), with invented data and the stub Ollama: import, members, prompts, datasets, index, stats."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
from chatsim import hw
from chatsim.app import Core
from chatsim.cli import main
from chatsim.dataset import MemberError, iter_chats, load_person
from chatsim.importers import ImporterError
from chatsim.importing import prepare_import, save_import, sniff_file
from chatsim.prompts import LANG_ZH_HANT, labels, system_prompt
from chatsim.runtime import make_simulator, resolve
from chatsim.settings import set_value
from chatsim.simulate import LiveTurn, build_messages, clean_bubble, label_pattern
from chatsim.store import StoreError, Vault, slugify
from samples import (GROUP_LINES, GROUP_MEMBERS, ME, ME_LINES, OTHER, SAMPLE_LINE_PHONE_GROUP, synthetic_line_pc,
                     synthetic_line_pc_group)
from stub_ollama import StubOllama

HARDWARE = {"os": "Windows", "ram_gb": 15.7, "gpus": [], "max_vram_gb": 0.0}
ALL_GROUP_TEXT = tuple(t for lines in GROUP_LINES.values() for t in lines) + ME_LINES


def run(*argv, inputs=None):
    out, err = io.StringIO(), io.StringIO()
    feed = iter(inputs or [])

    def fake_input(prompt=""):
        out.write(prompt)
        try:
            return next(feed)
        except StopIteration:
            raise EOFError from None

    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch("builtins.input", fake_input):
        code = main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


class GroupBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.vault = Vault(self.dir / "vault")
        self.export = self.dir / "group.txt"
        self.export.write_text(synthetic_line_pc_group(), encoding="utf-8")

    def save_group(self, pid="weekend", path=None):
        plan = prepare_import(self.vault, path or self.export, ME, person=pid, group=True)
        save_import(self.vault, plan)
        return plan


class GroupImportTests(GroupBase):
    def test_more_than_two_people_needs_the_group_option(self):
        with self.assertRaises(ImporterError) as cm:
            prepare_import(self.vault, self.export, ME)
        self.assertIn("--group", str(cm.exception))
        s = sniff_file(self.export)
        self.assertTrue(s.looks_like_group)
        self.assertEqual(len(s.participants), 4)

    def test_a_group_from_a_pc_export_needs_an_id(self):
        with self.assertRaises(ImporterError) as cm:
            prepare_import(self.vault, self.export, ME, group=True)
        self.assertIn("--person ID", str(cm.exception))

    def test_group_saved_with_kind_and_members(self):
        plan = self.save_group()
        self.assertTrue(plan.is_group)
        self.assertEqual((plan.pid, plan.members, plan.other), ("weekend", 3, ""))
        meta = self.vault.load_meta("weekend")
        self.assertEqual(meta["kind"], "group")
        self.assertEqual(meta["display_name"], "weekend")
        self.assertEqual(set(meta["participants"]), {ME, *GROUP_MEMBERS})
        person = load_person(self.vault, "weekend")
        self.assertTrue(person.is_group)
        self.assertEqual(sorted(person.members), sorted(GROUP_MEMBERS))
        self.assertNotIn(ME, person.members)

    def test_phone_export_names_the_group_in_its_header(self):
        path = self.dir / "phone.txt"
        path.write_text(SAMPLE_LINE_PHONE_GROUP, encoding="utf-8")
        s = sniff_file(path)
        self.assertEqual(s.format, "line_phone")
        self.assertTrue(s.looks_like_group)
        self.assertIsNone(s.suggested_me)              # the header names the group, not a participant
        plan = prepare_import(self.vault, path, ME, group=True)
        self.assertEqual((plan.pid, plan.display_name), (slugify("週末小組"), "週末小組"))
        self.assertEqual(len(plan.messages), 5)
        self.assertEqual(plan.system_events, 1)        # the line without a sender (someone joined)
        save_import(self.vault, plan)
        self.assertEqual(self.vault.load_meta(plan.pid)["display_name"], "週末小組")

    def test_a_new_member_is_added_at_the_end(self):
        self.save_group()
        before = load_person(self.vault, "weekend").members
        later = self.dir / "later.txt"
        later.write_text(synthetic_line_pc_group(days=3, seed=5, members=GROUP_MEMBERS + ("胖虎",)), encoding="utf-8")
        plan = prepare_import(self.vault, later, ME, person="weekend", group=True)
        save_import(self.vault, plan)
        after = load_person(self.vault, "weekend").members
        self.assertEqual(after[:len(before)], before)              # member numbers stay
        self.assertEqual(after[-1], "胖虎")

    def test_a_group_and_a_chat_of_two_do_not_mix(self):
        self.save_group()
        two = self.dir / "two.txt"
        two.write_text(synthetic_line_pc(days=2), encoding="utf-8")
        with self.assertRaises(StoreError) as cm:
            prepare_import(self.vault, two, ME, person="weekend")
        self.assertIn("group chat", str(cm.exception))
        save_import(self.vault, prepare_import(self.vault, two, ME))
        with self.assertRaises(StoreError):
            prepare_import(self.vault, self.export, ME, person=slugify(OTHER), group=True)

    def test_cli_sniff_import_members_persons_stats(self):
        code, out, _ = run("sniff", self.export)
        self.assertEqual(code, 0)
        self.assertIn("group chat: 4 people wrote; import it with --group --person ID", out)
        code, _, err = run("import", self.export, "--me", ME, "--vault", self.vault.root)
        self.assertEqual(code, 2)
        self.assertIn("--group", err)
        code, out, err = run("import", self.export, "--me", ME, "--group", "--person", "weekend", "--vault", self.vault.root)
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("group chat: 3 members besides you", out)
        self.assertIn("person id: weekend (new group chat)", out)
        self.assertIn("chatsim members weekend", out)
        code, out, _ = run("members", "weekend", "--vault", self.vault.root)
        self.assertEqual(code, 0)
        person = load_person(self.vault, "weekend")
        for i, name in enumerate(person.members, 1):
            self.assertRegex(out, rf"\b{i}\s+{name}\s+\(\d+ messages\)")
        code, out, _ = run("persons", "--vault", self.vault.root)
        self.assertIn("[line_pc, group of 3 + you]", out)
        code, out, _ = run("stats", "weekend", "--vault", self.vault.root)
        self.assertEqual(code, 0)
        self.assertIn("group chat: 3 members besides you", out)
        self.assertIn("member3", out)
        for name in GROUP_MEMBERS + (ME,):
            self.assertNotIn(name, out)                  # numbers, never names (D11)
        code, out, _ = run("stats", "weekend", "--json", "--vault", self.vault.root)
        stats = json.loads(out)
        self.assertEqual(list(stats["by_sender"]), ["me", "member1", "member2", "member3"])
        self.assertEqual(stats["members"], 3)
        self.assertEqual(sum(stats["by_sender"].values()), stats["messages"])


class GroupPersonTests(GroupBase):
    def setUp(self):
        super().setUp()
        self.save_group()
        self.person = load_person(self.vault, "weekend")

    def test_choosing_a_member(self):
        p = self.person
        with self.assertRaises(MemberError) as cm:
            p.other
        self.assertIn("--as NAME", str(cm.exception))
        second = p.members[1]
        self.assertEqual(p.choose(second).member, second)
        self.assertEqual(p.choose("2").member, second)            # by number
        self.assertIsNone(p.choose(None).member)
        with self.assertRaises(MemberError) as cm:
            p.choose("nobody")
        self.assertIn("Members: 1 ", str(cm.exception))
        with self.assertRaises(MemberError):
            p.choose("9")
        self.assertIn(p.most_active_member(), p.members)
        chosen = load_person(self.vault, "weekend", "3")
        self.assertEqual(chosen.member, p.members[2])

    def test_keys_labels_and_roles(self):
        p = self.person.choose("2")
        self.assertEqual(p.key_of(ME), "me")
        self.assertEqual([p.key_of(n) for n in p.members], ["m1", "m2", "m3"])
        self.assertEqual(p.key_of("not in the chat"), "m0")
        self.assertEqual((p.role_key("them"), p.role_key("me")), ("m2", "me"))
        self.assertEqual((p.live_role(p.members[1]), p.live_role(p.members[0]), p.live_role(ME)), ("them", "m1", "me"))
        lab = p.speaker_labels()
        self.assertEqual((lab["me"], lab["m1"], lab["m2"], lab["m0"]), ("我", p.members[0], p.members[1], "其他人"))
        self.assertEqual(p.speaker("them"), p.members[1])
        self.assertEqual(p.speaker("me"), "我")

    def test_exchanges_of_a_member(self):
        p = self.person.choose("阿美")
        exchanges = p.exchanges("them")
        self.assertTrue(exchanges)
        for ex in exchanges:
            self.assertEqual(ex.reply.sender, "阿美")
            self.assertNotEqual(ex.context[-1].sender, "阿美")
        self.assertTrue(any(t.sender not in (ME, "阿美") for ex in exchanges for t in ex.context))  # other members
        mine = self.person.exchanges("me")                       # role me needs no member
        self.assertTrue(all(ex.reply.sender == ME for ex in mine))

    def test_chat_records_say_who_wrote_each_line(self):
        p = self.person.choose("阿美")
        records = list(iter_chats(p.exchanges("them"), "阿美", "them", LANG_ZH_HANT, p))
        system = records[0]["messages"][0]["content"]
        self.assertEqual(system, system_prompt("them", LANG_ZH_HANT, "阿美"))
        self.assertIn("扮演「阿美」", system)
        for rec in records:
            msgs = rec["messages"]
            roles = [m["role"] for m in msgs[1:]]
            self.assertEqual(roles, ["user", "assistant"] * (len(roles) // 2))   # alternating, user first
            for m in msgs[1:-1]:
                if m["role"] == "user":
                    for line in m["content"].split("\n"):
                        self.assertRegex(line, r"^(我|小華|大雄)：")      # who wrote each line of the others
            for bubble in msgs[-1]["content"].split("\n"):
                self.assertIn(bubble, GROUP_LINES["阿美"])               # the reply: 阿美's own words, no label

    def test_live_prompt_and_label_cleaning(self):
        p = self.person.choose("阿美")
        examples = p.exchanges("them")[:2]
        msgs = build_messages(p, "them", [LiveTurn("me", ["週末去哪？"])], examples, LANG_ZH_HANT)
        self.assertIn("扮演「阿美」", msgs[0]["content"])
        self.assertIn("「阿美」的回覆是要模仿的對象", msgs[0]["content"])
        self.assertIn("阿美：", msgs[0]["content"])              # the examples' replies carry the member's name
        self.assertEqual(msgs[-1], {"role": "user", "content": "我：週末去哪？"})
        two = build_messages(p, "them", [LiveTurn("m1", ["我先到"]), LiveTurn("me", ["好"])], [], LANG_ZH_HANT)
        self.assertEqual(two[-1]["content"], f"{p.members[0]}：我先到\n我：好")
        pattern = label_pattern(p.members)
        self.assertEqual(clean_bubble("阿美：好啊", LANG_ZH_HANT, pattern), "好啊")
        self.assertEqual(clean_bubble("我：好啊", LANG_ZH_HANT, pattern), "好啊")
        self.assertEqual(clean_bubble("阿美很好", LANG_ZH_HANT, pattern), "阿美很好")

    def test_labels_of_a_chat_of_two_are_unchanged(self):
        self.assertEqual(labels(LANG_ZH_HANT), {"me": "我", "them": "對方"})
        self.assertNotIn("群組", system_prompt("them", LANG_ZH_HANT))


class GroupRuntimeTests(GroupBase):
    def setUp(self):
        super().setUp()
        self.stub = StubOllama().__enter__()
        self.addCleanup(self.stub.__exit__, None, None, None)
        for key, value in (("ollama_url", self.stub.url), ("chat_model", "stub-chat:1b"),
                           ("embedding_model", "stub-embed:1b"), ("examples", "3")):
            set_value(self.vault.root, key, value)
        self.save_group()

    def v(self, *argv, **kw):
        return run(*argv, "--vault", self.vault.root, **kw)

    def test_chat_needs_a_member(self):
        code, _, err = self.v("chat", "weekend", inputs=["在嗎"])
        self.assertEqual(code, 2)
        self.assertIn("Choose the member to simulate", err)
        self.assertIn("--as", err)

    def test_chat_as_a_member(self):
        self.stub.reply = "阿美：好啊～\n你呢？"
        code, out, err = self.v("chat", "weekend", "--as", "阿美", inputs=["週末去哪？", "/quit"])
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("simulating 阿美 (member", out)
        self.assertIn("them> 好啊～", out)                       # the name the model wrote was removed
        body = self.stub.chat_bodies()[-1]
        system = body["messages"][0]["content"]
        self.assertIn("扮演「阿美」", system)
        self.assertEqual(system.count("\n\n例 "), 3)
        examples = system.split("\n\n例 ")[1:]
        for ex in examples:
            self.assertRegex(ex.strip().splitlines()[-1], r"^阿美：")   # each example ends with 阿美's reply
        self.assertEqual(body["messages"][-1], {"role": "user", "content": "我：週末去哪？"})

    def test_index_every_member_without_names(self):
        code, out, err = self.v("index", "weekend")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("member1", out)
        self.assertIn("member3", out)
        for text in ALL_GROUP_TEXT + GROUP_MEMBERS:
            self.assertNotIn(text, out)
        raw = (self.vault.person_dir("weekend") / "index.sqlite").read_bytes()
        for name in GROUP_MEMBERS + (ME,):
            self.assertNotIn(name.encode("utf-8"), raw)          # no names (and no text) in the index file
        code, out, _ = self.v("chat", "weekend", "--as", "2", inputs=["在嗎"])
        self.assertIn("found by embedding search (stub-embed:1b)", out)
        code, out, _ = self.v("index", "weekend")
        self.assertIn("0 added", out)

    def test_index_one_member_then_another_is_missing(self):
        code, out, _ = self.v("index", "weekend", "--as", "1")
        self.assertEqual(code, 0, out)
        self.assertIn("member1", out)
        self.assertNotIn("member2", out)
        code, out, _ = self.v("chat", "weekend", "--as", "2", inputs=["在嗎"])
        self.assertIn("the index has no replies of member 2 yet (chatsim index PERSON --as 2)", out)

    def test_datasets_and_evaluation_files_use_member_numbers(self):
        code, out, err = self.v("export-finetune", "weekend", "--as", "阿美", "--split", "all")
        self.assertEqual((code, err), (0, ""), out)
        number = load_person(self.vault, "weekend").member_number("阿美")
        folder = self.vault.person_dir("weekend") / "datasets"
        data = folder / f"them-member{number}-all.jsonl"
        meta = json.loads((folder / f"them-member{number}-all.meta.json").read_text(encoding="utf-8"))
        self.assertTrue(data.is_file())
        self.assertEqual((meta["member"], meta["group"]), (number, True))
        manifest = json.dumps(meta, ensure_ascii=False)
        for name in GROUP_MEMBERS + (ME,):
            self.assertNotIn(name, manifest)
        code, _, err = self.v("export-finetune", "weekend")
        self.assertEqual(code, 2)
        self.assertIn("Choose the member", err)
        code, out, err = self.v("export-finetune", "weekend", "--role", "me")      # your own replies need no member
        self.assertEqual((code, err), (0, ""), out)
        code, out, err = self.v("eval-generate", "weekend", "--as", "阿美", "--limit", "2", "--test-fraction", "0.3")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn(f"--as {number} --candidates", out)
        files = list((self.vault.person_dir("weekend") / "evals").glob(f"candidates-them-member{number}-*.jsonl"))
        self.assertEqual(len(files), 1)

    def test_core_and_web_page_choose_a_member(self):
        core = Core(self.vault, hardware=HARDWARE, tiers=hw.load_tiers())
        [p] = core.persons()
        self.assertTrue(p["group"])
        self.assertEqual(sorted(p["members"]), sorted(GROUP_MEMBERS))
        conv, notes, person = core.open_conversation("weekend")
        self.assertEqual(person.member, person.most_active_member())
        conv, notes, person = core.open_conversation("weekend", "them", "大雄")
        self.assertEqual(person.member, "大雄")
        conv.add_typed(["在嗎"])
        bubbles, _ = conv.reply()
        self.assertTrue(bubbles)
        self.assertIn("扮演「大雄」", self.stub.chat_bodies()[-1]["messages"][0]["content"])
        res = core.build_index("weekend")
        self.assertGreater(res["items"], 0)
        from chatsim.webui import WebUI
        ui = WebUI(self.vault, resolve(self.vault))
        self.addCleanup(ui.server.server_close)
        [state] = ui.state()["persons"]
        self.assertEqual((state["group"], len(state["members"])), (True, 3))
        status, body = ui.new_session({"person": "weekend", "mode": "them", "member": "3"})
        self.assertEqual(status, 200, body)
        members = load_person(self.vault, "weekend").members
        self.assertEqual((body["name"], body["member"], body["group"]), (members[2], 3, "weekend"))
        status, body = ui.new_session({"person": "weekend", "mode": "them", "member": "nobody"})
        self.assertEqual(status, 400)

    def test_simulator_for_role_me_needs_no_member(self):
        rt = resolve(self.vault)
        person = load_person(self.vault, "weekend")
        sim = make_simulator(self.vault, person, rt, "lexical")
        transcript = [LiveTurn("m1", ["今天誰有空？"])]
        bubbles, _ = sim.reply(transcript, "me")
        self.assertTrue(bubbles)
        msgs = self.stub.chat_bodies()[-1]["messages"]
        self.assertIn("扮演「我」", msgs[0]["content"])
        self.assertEqual(msgs[-1]["content"], f"{person.members[0]}：今天誰有空？")


if __name__ == "__main__":
    unittest.main()
