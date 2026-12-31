"""Synthetic chat samples.

Everything here is invented. NEVER paste real chat content (names, quotes,
numbers) into tests, docs or fixtures - see AGENTS.md, rule 1.
"""
import random
from datetime import date, timedelta

ME = "小明"
OTHER = "小華"

# Invented phrases for synthetic_line_pc: "me" writes longer questions, "them" short replies with ～ and 哈哈.
ME_LINES = ("今天好累喔，你呢？", "晚餐要吃什麼？", "你現在在幹嘛？", "明天要上班嗎？", "週末要不要去看電影？",
            "我到家了", "你有看到那個新聞嗎？", "外面下雨了耶", "好想睡覺", "等一下打給你可以嗎？")
THEM_LINES = ("還好吧", "吃麵好了～", "在看劇", "要啊", "好啊～", "辛苦了", "有看到", "記得帶傘", "早點睡",
              "好喔", "哈哈哈", "真的假的", "可以啊～", "我也是")


def synthetic_line_pc(days=12, seed=7, start=date(2026, 3, 2)):
    """An invented LINE PC export: `days` days, a few exchanges each evening, deterministic for a seed.

    "them" (OTHER) answers 1 minute later with 1-2 short bubbles, sometimes a sticker; "me" (ME) opens.
    """
    rng = random.Random(seed)
    weekdays = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    out = []
    for d in range(days):
        day = start + timedelta(days=d)
        out.append(f"{day:%Y.%m.%d} {weekdays[day.weekday()]}")
        minute = 20 * 60 + rng.randrange(0, 30)
        for _ in range(rng.randrange(3, 6)):
            hh, mm = divmod(minute, 60)
            out.append(f"{hh:02d}:{mm:02d} {ME} {rng.choice(ME_LINES)}")
            hh, mm = divmod(minute + 1, 60)
            out.append(f"{hh:02d}:{mm:02d} {OTHER} {rng.choice(THEM_LINES)}")
            if rng.random() < 0.4:
                out.append(f"{hh:02d}:{mm:02d} {OTHER} {rng.choice(THEM_LINES + ('Stickers',))}")
            minute += rng.randrange(5, 15)
    return "\n".join(out) + "\n"

# LINE PC export style, CRLF line endings, English placeholders.
# 11 messages + 1 system line; message 4 spans several lines; two identical
# "ok" in one minute; one message with a link and a phone number.
SAMPLE_LINE_PC = (
    "2026.01.05 Monday\r\n"
    "09:00 小明 早安\r\n"
    "09:01 小華 早\r\n"
    "09:01 小華 今天要幹嘛\r\n"
    "09:05 小明 第一行\r\n"
    "第二行\r\n"
    "\r\n"
    "第四行\r\n"
    "09:06 小華 Stickers\r\n"
    "09:10 小明 看這個https://example.com/a?b=1，然後打 0912-345-678\r\n"
    "09:12 Message unsent.\r\n"
    "2026.01.06 Tuesday\r\n"
    "20:30 小華 ok\r\n"
    "20:30 小華 ok\r\n"
    "20:31 小明 Photos\r\n"
    "20:35 小華 好喔\r\n"
    "20:40 小明 Missed call\r\n"
)

MULTILINE_TEXT = "第一行\n第二行\n\n第四行"

# LINE notices written under a name (all invented): 4 notices are skipped, a call duration
# becomes kind call, a bare file name kind file; typed text that only looks similar stays text.
SAMPLE_LINE_PC_EVENTS = (
    "2026.02.02 Monday\n"
    "10:00 小明 在嗎\n"
    "10:01 小華 unsent a message.\n"
    "10:02 小華 03:25\n"
    "10:05 小明 1:02:03\n"
    "10:06 小華 Gifted you some stickers!\n"
    "10:07 小明 made an <u>announcement</u>.\n"
    "10:08 小明 您已完成NT$500的轉帳。\n"
    "10:09 小華 報告 v2.pdf\n"
    "10:10 小華 10:30 見\n"
    "10:11 小明 我等下轉帳給你\n"
    "10:12 小華 好\n"
    "10:13 Message unsent.\n"
)

# LINE phone export style (Traditional Chinese interface, docs/LINE_PHONE_FORMAT.md), all invented.
# 12 messages: a sticker, a video, a photo, a call, a message of several lines in quotes, a tab inside
# the text, an unknown bracket word kept as text, and a date with the wrong weekday inside a message
# (2026-12-30 is a Wednesday); 2 notices are skipped (an unsent message, a line without a sender).
SAMPLE_LINE_PHONE = (
    "[LINE] 與小華的聊天記錄\n"
    "儲存日期： 2026/02/01 10:00\n"
    "\n"
    "2026/01/05（一）\n"
    "09:00\t小明\t早安\n"
    "09:01\t小華\t[貼圖]\n"
    "09:01\t小華\t今天要幹嘛\n"
    "09:05\t小明\t\"第一行\n"
    "第二行\n"
    "\n"
    "第四行\"\n"
    "09:06\t小華\t[影片]\n"
    "09:07\t小明\t欄位\t裡有 tab\n"
    "09:08\t小華\t[照片]\n"
    "09:10\t小明\t☎ 您已取消通話\n"
    "09:11\t小華\t[哭哭]\n"
    "09:12\t小華\t小華已收回訊息\n"
    "09:13\t一行沒有寄件人的通知\n"
    "\n"
    "2026/01/06（二）\n"
    "20:30\t小華\t晚上見\n"
    "20:31\t小明\t要記得\n"
    "2026/12/30（一）\n"
    "20:35\t小華\t好喔\n"
)

# The same layout from a phone set to 12-hour time (上午 = a.m., 下午 = p.m.), with weekday variants.
SAMPLE_LINE_PHONE_12H = (
    "[LINE] 與小華的聊天記錄\n"
    "2026/01/04(星期天)\n"
    "上午12:05\t小明\t還沒睡\n"
    "2026/01/05(週一)\n"
    "上午9:30\t小華\t早\n"
    "下午12:10\t小明\t午餐\n"
    "下午9:05\t小華\t晚安\n"
)

# A group chat (P8-4), all invented: ME and three members; each member answers in their own words,
# so tests can tell whose replies became examples.
GROUP_MEMBERS = ("小華", "阿美", "大雄")
GROUP_LINES = {
    "小華": ("好啊～", "我也要", "哈哈哈", "可以啊～"),
    "阿美": ("我晚點到喔", "誰要買飲料？", "我帶點心", "收到！"),
    "大雄": ("我不行QQ", "下次吧", "幾點？", "在路上了"),
}


def synthetic_line_pc_group(days=10, seed=11, start=date(2026, 4, 6), members=GROUP_MEMBERS):
    """An invented LINE PC export of a group chat: ME asks, two or three members answer, a minute apart."""
    rng = random.Random(seed)
    weekdays = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    out = []
    for d in range(days):
        day = start + timedelta(days=d)
        out.append(f"{day:%Y.%m.%d} {weekdays[day.weekday()]}")
        minute = 19 * 60 + rng.randrange(0, 30)
        for _ in range(rng.randrange(2, 4)):
            hh, mm = divmod(minute, 60)
            out.append(f"{hh:02d}:{mm:02d} {ME} {rng.choice(ME_LINES)}")
            for k, member in enumerate(rng.sample(members, rng.randrange(2, len(members) + 1))):
                hh, mm = divmod(minute + 1 + k, 60)
                out.append(f"{hh:02d}:{mm:02d} {member} {rng.choice(GROUP_LINES.get(member, THEM_LINES))}")
            minute += rng.randrange(8, 15)
    return "\n".join(out) + "\n"


# A LINE phone export of a group chat: the header names the group (no 與). The line without a sender
# (someone joined) is a notice. 5 messages from 4 people.
SAMPLE_LINE_PHONE_GROUP = (
    "[LINE] 週末小組的聊天記錄\n"
    "儲存日期： 2026/03/01 09:00\n"
    "\n"
    "2026/02/07（六）\n"
    "10:00\t小明\t早安各位\n"
    "10:01\t小華\t早～\n"
    "10:02\t阿美\t今天去哪？\n"
    "10:03\t大雄加入群組\n"
    "10:05\t大雄\t大家好\n"
    "10:06\t小明\t歡迎！\n"
)


# ---------------------------------------------------------------- Telegram and WhatsApp (P8-3), all invented
import json as _json


def _telegram(name, chat_type, messages):
    return _json.dumps({"name": name, "type": chat_type, "id": 1000001, "messages": messages},
                       ensure_ascii=False, indent=1)


# Telegram Desktop result.json of one chat (docs/TELEGRAM_FORMAT.md). 14 messages after parsing: a link inside
# a list of text pieces, a photo with a caption (two messages), a sticker (its emoji is not text), a voice message,
# a round video, a call (service phone_call), a message of several lines that was edited, two identical "ok" in
# one minute, a location, an empty message, bold text pieces; 2 skipped: a forwarded message and a pinned notice.
SAMPLE_TELEGRAM = _telegram(OTHER, "personal_chat", [
    {"id": 1, "type": "message", "date": "2026-01-05T09:00:12", "from": ME, "from_id": "user1", "text": "早安"},
    {"id": 2, "type": "message", "date": "2026-01-05T09:01:05", "from": OTHER, "from_id": "user2",
     "text": ["看這個 ", {"type": "link", "text": "https://example.com/a"}]},
    {"id": 3, "type": "message", "date": "2026-01-05T09:01:40", "from": OTHER, "from_id": "user2",
     "photo": "photos/photo_1@05-01-2026_09-01-40.jpg", "width": 800, "height": 600, "text": "海邊"},
    {"id": 4, "type": "message", "date": "2026-01-05T09:02:00", "from": ME, "from_id": "user1",
     "file": "stickers/sticker.webp", "media_type": "sticker", "sticker_emoji": "😂", "text": ""},
    {"id": 5, "type": "message", "date": "2026-01-05T09:03:00", "from": OTHER, "from_id": "user2",
     "file": "voice_messages/audio_1.ogg", "media_type": "voice_message", "duration_seconds": 3, "text": ""},
    {"id": 6, "type": "message", "date": "2026-01-05T09:04:00", "from": ME, "from_id": "user1",
     "file": "round_video_messages/file_1.mp4", "media_type": "video_message", "text": ""},
    {"id": 7, "type": "service", "date": "2026-01-05T09:05:00", "actor": ME, "actor_id": "user1",
     "action": "phone_call", "duration_seconds": 42, "discard_reason": "hangup", "text": ""},
    {"id": 8, "type": "service", "date": "2026-01-05T09:06:00", "actor": OTHER, "actor_id": "user2",
     "action": "pin_message", "message_id": 1, "text": ""},
    {"id": 9, "type": "message", "date": "2026-01-05T09:07:00", "from": OTHER, "from_id": "user2",
     "forwarded_from": "某個頻道", "text": "轉傳的文字"},
    {"id": 10, "type": "message", "date": "2026-01-05T09:08:00", "edited": "2026-01-05T09:09:00", "from": ME,
     "from_id": "user1", "text": MULTILINE_TEXT},
    {"id": 11, "type": "message", "date": "2026-01-06T20:30:00", "from": OTHER, "from_id": "user2", "text": "ok"},
    {"id": 12, "type": "message", "date": "2026-01-06T20:30:30", "from": OTHER, "from_id": "user2", "text": "ok"},
    {"id": 13, "type": "message", "date": "2026-01-06T20:31:00", "from": ME, "from_id": "user1",
     "location_information": {"latitude": 25.0, "longitude": 121.5}, "text": ""},
    {"id": 14, "type": "message", "date": "2026-01-06T20:32:00", "from": OTHER, "from_id": "user2", "text": ""},
    {"id": 15, "type": "message", "date": "2026-01-06T20:33:00", "from": ME, "from_id": "user1",
     "text": [{"type": "bold", "text": "好"}, "喔"]},
])

# A Telegram group: the chat's name is the group's name; 5 messages from 4 people, 1 notice (members invited).
SAMPLE_TELEGRAM_GROUP = _telegram("週末小組", "private_supergroup", [
    {"id": 1, "type": "service", "date": "2026-02-07T09:59:00", "actor": ME, "actor_id": "user1",
     "action": "invite_members", "members": [OTHER], "text": ""},
    {"id": 2, "type": "message", "date": "2026-02-07T10:00:00", "from": ME, "from_id": "user1", "text": "早安各位"},
    {"id": 3, "type": "message", "date": "2026-02-07T10:01:00", "from": OTHER, "from_id": "user2", "text": "早～"},
    {"id": 4, "type": "message", "date": "2026-02-07T10:02:00", "from": "阿美", "from_id": "user3", "text": "今天去哪？"},
    {"id": 5, "type": "message", "date": "2026-02-07T10:05:00", "from": "大雄", "from_id": "user4", "text": "大家好"},
    {"id": 6, "type": "message", "date": "2026-02-07T10:06:00", "from": ME, "from_id": "user1", "text": "歡迎！"},
])

# "Export Telegram data" of a whole account: many chats under "chats"; chatsim refuses it.
SAMPLE_TELEGRAM_ACCOUNT = _json.dumps({
    "about": "Here is the data you requested.",
    "personal_information": {"first_name": ME},
    "chats": {"about": "This page lists all chats from this export.",
              "list": [_json.loads(SAMPLE_TELEGRAM)]},
}, ensure_ascii=False, indent=1)

# WhatsApp on Android, 24-hour time, day first (13/01 decides). 10 messages: media without the file, a message of
# several lines, an edited message, a location, a photo with its file and a caption (two messages), two "ok" in
# one minute; 2 skipped: the encryption notice (no name) and a deleted message.
SAMPLE_WHATSAPP_ANDROID = (
    "13/01/2026, 20:59 - Messages and calls are end-to-end encrypted. No one outside of this chat, not even "
    "WhatsApp, can read or listen to them. Tap to learn more.\n"
    f"13/01/2026, 21:00 - {ME}: 早安\n"
    f"13/01/2026, 21:01 - {OTHER}: <Media omitted>\n"
    f"13/01/2026, 21:01 - {OTHER}: 今天要幹嘛\n"
    f"13/01/2026, 21:05 - {ME}: 第一行\n第二行\n\n第四行\n"
    f"13/01/2026, 21:06 - {OTHER}: This message was deleted\n"
    f"13/01/2026, 21:07 - {ME}: 改過的訊息 <This message was edited>\n"
    f"14/01/2026, 08:30 - {OTHER}: location: https://maps.google.com/?q=25.03,121.56\n"
    f"14/01/2026, 08:31 - {ME}: IMG-20260114-WA0001.jpg (file attached)\n早餐\n"
    f"14/01/2026, 08:32 - {OTHER}: ok\n"
    f"14/01/2026, 08:32 - {OTHER}: ok\n"
)

# WhatsApp on Android in the US: month first (1/13 decides), 12-hour time with a narrow space before AM/PM.
SAMPLE_WHATSAPP_US = (
    f"1/13/26, 9:00\u202fPM - {ME}: 晚安\n"
    f"1/13/26, 9:01\u202fPM - {OTHER}: 晚安～\n"
    f"1/14/26, 12:05\u202fAM - {ME}: 還沒睡\n"
    f"1/14/26, 12:30\u202fPM - {OTHER}: 午餐\n"
)

# WhatsApp on an iPhone: seconds, brackets, and the invisible mark U+200E before lines WhatsApp wrote. The
# encryption notice is written under the chat's name (the other person). 7 messages: a photo, a sticker, a
# document, a missed call, an edited message; 2 skipped: the encryption notice and a deleted message.
SAMPLE_WHATSAPP_IOS = (
    f"\u200e[5/1/26, 21:00:00] {OTHER}: \u200eMessages and calls are end-to-end encrypted. No one outside of this "
    "chat, not even WhatsApp, can read or listen to them.\n"
    f"[5/1/26, 21:00:10] {ME}: 嗨\n"
    f"\u200e[5/1/26, 21:01:00] {OTHER}: \u200eimage omitted\n"
    f"\u200e[5/1/26, 21:01:30] {OTHER}: \u200esticker omitted\n"
    f"\u200e[5/1/26, 21:02:00] {ME}: \u200enotes.pdf \u2022 \u200e2 pages \u200edocument omitted\n"
    f"\u200e[5/1/26, 21:03:00] {OTHER}: \u200eMissed voice call\n"
    f"\u200e[5/1/26, 21:04:00] {ME}: \u200eYou deleted this message.\n"
    f"[5/1/26, 21:05:00] {OTHER}: 好喔 \u200e<This message was edited>\n"
    f"[17/1/26, 9:00:00] {ME}: 早\n"
)

# Every day is 12 or less and the dates go forward both ways (1 February and 3 February, or 2 January and
# 2 March): only the owner can tell (--date-order).
SAMPLE_WHATSAPP_AMBIGUOUS = (
    f"1/2/26, 10:00 - {ME}: 早安\n"
    f"1/2/26, 10:01 - {OTHER}: 早\n"
    f"3/2/26, 18:00 - {ME}: 下班了\n"
    f"3/2/26, 18:05 - {OTHER}: 辛苦了\n"
)

# A WhatsApp group on Android: 3 notices without a name (one has ": " inside a quoted subject); 5 messages from 4 people.
SAMPLE_WHATSAPP_GROUP = (
    f"5/1/26, 20:00 - {ME} created group \"週末小組\"\n"
    f"5/1/26, 20:00 - {ME} added {OTHER}, 阿美 and 大雄\n"
    f"5/1/26, 20:01 - {ME}: 早安各位\n"
    f"5/1/26, 20:02 - {OTHER}: 早～\n"
    "5/1/26, 20:03 - 阿美 changed the subject from \"週末小組\" to \"週末小組: 爬山\"\n"
    "5/1/26, 20:04 - 阿美: 今天去哪？\n"
    "5/1/26, 20:05 - 大雄: 大家好\n"
    f"13/1/26, 20:06 - {ME}: 歡迎！\n"
)

# The same group from an iPhone: notices come under the group's name with the invisible mark, so the group's
# name is the chat's name and never a member. 4 messages from 4 people.
SAMPLE_WHATSAPP_IOS_GROUP = (
    "\u200e[5/1/26, 20:00:00] 週末小組: \u200eMessages and calls are end-to-end encrypted. No one outside of this "
    "chat, not even WhatsApp, can read or listen to them.\n"
    f"\u200e[5/1/26, 20:00:00] 週末小組: \u200e{ME} created group \u201c週末小組\u201d\n"
    f"\u200e[5/1/26, 20:00:01] 週末小組: \u200e{ME} added {OTHER}\n"
    f"[5/1/26, 20:01:00] {ME}: 早安\n"
    f"[5/1/26, 20:02:00] {OTHER}: 早\n"
    "[5/1/26, 20:03:00] 阿美: 今天去哪？\n"
    "[13/1/26, 20:03:00] 大雄: 大家好\n"
)
