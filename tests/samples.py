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
