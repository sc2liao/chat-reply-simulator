"""Synthetic chat samples.

Everything here is invented. NEVER paste real chat content (names, quotes,
numbers) into tests, docs or fixtures - see AGENTS.md, rule P1.
"""

ME = "小明"
OTHER = "小華"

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
