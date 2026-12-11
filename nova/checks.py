"""Checks on what Qwen writes about messages, done in code.

Two failures matter: a date that is wrong, and a draft that agrees to or promises something
the owner never said. Dates are worked out here and handed to the model; what comes back is
checked again. Pattern based: it catches the common cases, not every possible wording.
"""
import re
from datetime import date, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december"]
CHINESE_DAYS = "一二三四五六日"
MONTH = r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
WEEKDAY = r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
DAY_WORD = re.compile(
    r"\b" + WEEKDAY + r"\b|(?:星期|周|礼拜)([一二三四五六日天])|\b(today|tonight|tomorrow)\b|(今天|今晚|明天|后天)", re.I)


def message_date(message):
    return date(*map(int, message["time"][:10].split("-")))


def long_date(day):
    return "%s %d %s %d" % (WEEKDAYS[day.weekday()].title(), day.day,
                            MONTHS[day.month - 1].title(), day.year)


def meant(match, said_on):
    """The date a word like "Saturday" or 明天 refers to, from the day it was written."""
    weekday, chinese, relative, chinese_relative = match.groups()
    if weekday or chinese:
        wanted = (WEEKDAYS.index(weekday.lower()) if weekday
                  else CHINESE_DAYS.index("日" if chinese == "天" else chinese))
        return said_on + timedelta(days=(wanted - said_on.weekday()) % 7)
    word = (relative or chinese_relative).lower()
    return said_on + timedelta(days={"tomorrow": 1, "明天": 1, "后天": 2}.get(word, 0))


def day_notes(messages):
    """Lines such as: "Saturday" (written Friday 11 December 2026) = Saturday 12 December 2026."""
    notes = []
    for m in messages:
        for match in DAY_WORD.finditer(m["text"]):
            note = '"%s", written on %s, means %s' % (
                match.group(0), long_date(message_date(m)), long_date(meant(match, message_date(m))))
            if note not in notes:
                notes.append(note)
    return notes[-8:]


def dates_in(text, year):
    """Calendar dates written out in text, as (date or None if impossible, words)."""
    found = []
    patterns = (
        (r"\b(\d{4})-(\d\d)-(\d\d)\b", lambda g: (g[0], g[1], g[2])),
        (r"\b" + MONTH + r"\.? (\d{1,2})(?:st|nd|rd|th)?\b(?:,? (\d{4}))?",
         lambda g: (g[2] or year, g[0], g[1])),
        (r"\b(\d{1,2})(?:st|nd|rd|th)? " + MONTH + r"\b(?:,? (\d{4}))?",
         lambda g: (g[2] or year, g[1], g[0])),
        (r"(?:(\d{4})\s*年\s*)?(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]",
         lambda g: (g[0] or year, g[1], g[2])),
    )
    for pattern, order in patterns:
        for match in re.finditer(pattern, text, re.I):
            y, m, d = order(match.groups())
            if not str(m).isdigit():
                m = [name[:3] for name in MONTHS].index(m[:3].lower()) + 1
            try:
                found.append((date(int(y), int(m), int(d)), match.group(0), match.start()))
            except ValueError:
                found.append((None, match.group(0), match.start()))
    return found


def date_problems(summary, messages):
    """Dates in a summary that the messages do not support."""
    if not messages:
        return []
    year = message_date(messages[-1]).year
    known = set()
    for m in messages:
        said = message_date(m)
        known.add(said)
        known.update(meant(x, said) for x in DAY_WORD.finditer(m["text"]))
        known.update(d for d, _, _ in dates_in(m["text"], year) if d)
    problems = []
    for day, words, start in dates_in(summary, year):
        before = summary[max(0, start - 16):start]
        after = summary[start + len(words):start + len(words) + 10]
        named = (re.search(WEEKDAY + r"[,，]?\s*\(?\s*$", before, re.I)
                 or re.search(r"^\s*[\(（,，]?\s*" + WEEKDAY, after, re.I))
        if day is None or day not in known:
            problems.append(words)
        elif named and WEEKDAYS.index(named.group(1).lower()) != day.weekday():
            problems.append("%s %s" % (named.group(1), words))
    return problems


# --- unsupported commitments -----------------------------------------------------
CLOCK = re.compile(
    r"\b(\d{1,2})(?::(\d\d))?\s*([ap])\.?m\.?(?![a-z])|\b(\d{1,2}):(\d\d)\b|"
    r"([0-9一二两三四五六七八九十]{1,3})\s*点", re.I)
WHEN = re.compile(
    r"\b(?:by |before |this |next )?(?:" + WEEKDAY[1:-1] + r"|today|tonight|tomorrow|weekend|"
    r"(?:early |late )?(?:morning|afternoon|evening)|noon|midnight|end of (?:the )?(?:day|week)|"
    r"next week|within \w+ (?:minutes|hours|days))\b|(?:星期|周|礼拜)[一二三四五六日天末]|今天|今晚|明天|后天|下周|马上|尽快", re.I)
MONEY = re.compile(r"[$￥¥]\s?\d[\d,.]*|\b\d[\d,.]*\s?(?:dollars|sgd|bucks)\b|\d+\s*(?:元|块)", re.I)
DONE = re.compile(
    r"\b(?:booked|sent|paid|transferred|ordered|arranged|reserved|confirmed|done it|attached)\b|"
    r"(?:订|发|付|寄|转|买)(?:好)?了", re.I)
AGREES = re.compile(
    r"^\s*(?:yes\b|yep\b|yeah\b|sure\b|ok(?:ay)?\b(?!,? (?:let me|i'll check))|no problem|sounds good|"
    r"deal\b|confirmed\b|可以|没问题|沒問題|好的|行[，,。!！]|好[，,。!！啊呀])|"
    r"\b(?:that works|works for me|see you (?:then|there|at|on)|i(?:'m| am) in|count me in)\b|没问题|沒問題", re.I)
PROMISES = re.compile(
    r"\b(?:i|we)(?:'ll| will| shall| can| am going to|'m going to)\s+(?!(?:need to )?(?:check|ask|see|confirm|get back|let you know|find out|verify|think|have a look))\w+|"
    r"我(?:们)?(?:会|来|去|将)(?!.{0,2}(?:看|问|查|确认|考虑|核实))", re.I)


def _same_words(text):
    """周日, 星期天 and 礼拜天 are the same day."""
    text = re.sub(r"星期|礼拜|禮拜", "周", text.lower())
    return text.replace("周天", "周日")


def _clock(match):
    h, m, ap, h24, m24, chinese = match.groups()
    if chinese:
        digits = {c: i for i, c in enumerate("零一二三四五六七八九十")}
        digits["两"] = 2
        value = int(chinese) if chinese.isdigit() else sum(digits.get(c, 0) for c in chinese)
        return value % 12
    return int(h or h24) % 12


def unsupported(draft, messages, wish=""):
    """Warnings for anything in a draft that the owner has not said or decided."""
    owner = wish + " " + " ".join(m["text"] for m in messages if m["mine"])
    everyone = wish + " " + " ".join(m["text"] for m in messages)
    problems = []
    hours = {_clock(x) for x in CLOCK.finditer(everyone)}
    for match in CLOCK.finditer(draft):
        if _clock(match) not in hours:
            problems.append("gives a time nobody mentioned (%s)" % match.group(0).strip())
    for match in WHEN.finditer(draft):
        words = match.group(0)
        core = re.sub(r"^(?:by|before|this|next) ", "", words, flags=re.I)
        if _same_words(core) not in _same_words(everyone):
            problems.append("gives a timing nobody mentioned (“%s”)" % words)
    amounts = {re.sub(r"[^\d]", "", x) for x in re.findall(r"\d[\d,]*", everyone)}
    for match in MONEY.finditer(draft):
        if re.sub(r"[^\d]", "", match.group(0)) not in amounts:
            problems.append("states an amount nobody mentioned (%s)" % match.group(0))
    done = DONE.search(draft)
    if done and not re.search(re.escape(done.group(0)), owner, re.I):
        problems.append("says something has been done (“%s”)" % done.group(0))
    if wish.strip():
        said = {_clock(x) for x in CLOCK.finditer(draft)}
        for match in CLOCK.finditer(wish):
            if _clock(match) not in said:
                problems.append("leaves out the time you gave (%s)" % match.group(0).strip())
        added = PROMISES.search(draft)
        if added and not re.search(r"\b(?:i|we)(?:'ll| will| can)\b|\bwill\b|我(?:们)?(?:会|来|去|将)|会", wish, re.I):
            problems.append("adds a promise you didn't make (“%s”)" % added.group(0))
    else:
        if AGREES.search(draft):
            problems.append("agrees to something you haven't decided")
        promise = PROMISES.search(draft)
        if promise:
            problems.append("makes a promise for you (“%s”)" % promise.group(0))
    return list(dict.fromkeys(problems))
