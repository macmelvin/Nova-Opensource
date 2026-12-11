"""Deterministic English and Chinese date, time and priority reading (Singapore time).

The language model is never asked to do date arithmetic. Anything unclear becomes a
question for the user instead of a guess.
"""
import re
from datetime import date, datetime, timedelta, timezone

SGT = timezone(timedelta(hours=8), "SGT")  # Singapore has no daylight saving

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
WEEKDAY_RE = (r"(monday|mon|tuesday|tues|tue|wednesday|wed|thursday|thurs|thur|thu|friday|fri|"
              r"saturday|sunday)")
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
MONTH_RE = (r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
            r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
ZH_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6,
             "七": 7, "八": 8, "九": 9}
ZH_NUM = r"([0-9]{1,2}|[零一二两三四五六七八九十]{1,3})"
ZH_WEEKDAY = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}


def now_sg():
    return datetime.now(SGT)


def number(text):
    """Arabic or simple Chinese numeral up to 99."""
    if text.isdigit():
        return int(text)
    if "十" in text:
        tens, _, ones = text.partition("十")
        return ZH_DIGITS.get(tens, 1) * 10 + ZH_DIGITS.get(ones, 0)
    return ZH_DIGITS.get(text, 0)


def is_chinese(text):
    return any("一" <= c <= "鿿" for c in text)


def label(day, chinese):
    if chinese:
        return "%d月%d日（周%s）" % (day.month, day.day, "一二三四五六日"[day.weekday()])
    return "%s %d %s %d" % (WEEKDAYS[day.weekday()][:3].title(), day.day,
                            MONTHS[day.month - 1].title(), day.year)


def priority_of(text):
    t = text.lower()
    if re.search(r"not urgent|low priority|no rush|不急|不紧急|低优先", t):
        return "low"
    if re.search(r"\burgent|\basap\b|immediately|紧急|马上|立刻|尽快", t):
        return "urgent"
    if re.search(r"high priority|\bimportant\b|重要|高优先", t):
        return "high"
    return "normal"


REPEAT_PATTERNS = (
    ("weekdays", r"\b(?:every|each) (?:week ?day|working day)\b|\bon weekdays\b|每个?工作日"),
    ("daily", r"\b(?:every|each) ?day\b|\bdaily\b|每天|每日"),
    ("daily", r"\b(?:every|each) (?=morning|afternoon|evening|night)|每(?=天?早上|晚|天晚)"),
    ("weekly", r"\b(?:every|each) week\b|\bweekly\b|每个?(?:周|星期|礼拜)(?![一二三四五六日天])"),
    ("weekly", r"\b(?:every|each) (?=(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*day\b)|每(?=个?(?:周|星期|礼拜)[一二三四五六日天])"),
    ("monthly", r"\b(?:every|each) month\b|\bmonthly\b|每个?月"),
)


def repeat_of(text):
    """Return (repeat, text without the repeating words)."""
    for repeat, pattern in REPEAT_PATTERNS:
        if re.search(pattern, text, re.I):
            rest = re.sub(pattern, " ", text, flags=re.I)
            return repeat, rest.replace("个周", "周").replace("个星期", "星期")
    return "", text


def parse(text, now=None):
    """Return {"due_date", "due_time", "questions", "spans"}."""
    now = now or now_sg()
    today = now.date()
    zh = is_chinese(text)
    work = text.lower()
    spans, dates, times, questions = [], [], [], []
    period = None  # "am" or "pm" implied by words such as "tonight" or 下午

    def say(chinese_text, english_text):
        return chinese_text if zh else english_text

    def day_options(*days, none=True):
        options = [{"label": label(d, zh), "value": d.isoformat()} for d in days]
        if none:
            options.append({"label": say("不设日期", "No date"), "value": ""})
        return options

    def take(pattern):
        """Find matches and blank them so later patterns cannot reuse the text."""
        nonlocal work
        found = list(re.finditer(pattern, work))
        for m in found:
            spans.append(m.span())
            work = work[:m.start()] + " " * (m.end() - m.start()) + work[m.end():]
        return found

    def add_day(offset):
        dates.append(today + timedelta(days=offset))

    def add_calendar(year, month, day):
        try:
            if year:
                dates.append(date(year, month, day))
                return
            candidate = date(today.year, month, day)
            if candidate < today:
                candidate = date(today.year + 1, month, day)
            dates.append(candidate)
        except ValueError:
            questions.append({"field": "due_date", "options": day_options(), "text": say(
                "这个日期不存在，请选择正确的日期。", "That date does not exist. Which date?")})

    def ask_date(chinese_text, english_text, *days):
        questions.append({"field": "due_date", "text": say(chinese_text, english_text),
                          "options": day_options(*days)})

    # --- relative durations ---
    for m in take(r"\bin (\d{1,3}) ?(minutes?|mins?|hours?|hrs?)\b|" + ZH_NUM + r"个?(分钟|小时)(?:之?后)"):
        amount = int(m.group(1)) if m.group(1) else number(m.group(3))
        unit = m.group(2) or m.group(4)
        delta = timedelta(hours=amount) if unit.startswith(("h", "小")) else timedelta(minutes=amount)
        target = now + delta
        dates.append(target.date())
        times.append(target.strftime("%H:%M"))
    for m in take(r"\bin (\d{1,3}) (days?|weeks?)\b|" + ZH_NUM + r"(天|个星期|周)(?:之?后)"):
        amount = int(m.group(1)) if m.group(1) else number(m.group(3))
        unit = m.group(2) or m.group(4)
        add_day(amount * (1 if unit.startswith(("d", "天")) else 7))

    # --- explicit calendar dates ---
    for m in take(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"):
        add_calendar(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    for m in take(r"\b(\d{1,2})(?:st|nd|rd|th)? (?:of )?" + MONTH_RE + r"\b(?:,? (\d{4}))?"):
        add_calendar(int(m.group(3) or 0), MONTHS.index(m.group(2)[:3]) + 1, int(m.group(1)))
    for m in take(r"\b" + MONTH_RE + r" (\d{1,2})(?:st|nd|rd|th)?\b(?:,? (\d{4}))?"):
        add_calendar(int(m.group(3) or 0), MONTHS.index(m.group(1)[:3]) + 1, int(m.group(2)))
    for m in take(r"(?:" + ZH_NUM + r"月)" + ZH_NUM + r"[日号]"):
        add_calendar(0, number(m.group(1)), number(m.group(2)))
    # Singapore writes day/month.
    for m in take(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(\d{4}))?(?![\d/])"):
        add_calendar(int(m.group(3) or 0), int(m.group(2)), int(m.group(1)))

    # --- named days ---
    for pattern, offset in ((r"\bday after (?:tomorrow|tmr)\b|大后天", None),
                            (r"后天", 2),
                            (r"\b(?:tomorrow|tmr|tmrw)\b|明天|明日", 1),
                            (r"\btoday\b|今天|今日", 0)):
        for m in take(pattern):
            add_day(offset if offset is not None else (3 if m.group(0) == "大后天" else 2))
    for m in take(r"\btonight\b|今晚|今夜"):
        add_day(0)
        period = "pm"
    for m in take(r"明晚|明早"):
        add_day(1)
        period = "pm" if m.group(0) == "明晚" else "am"

    # --- vague periods: always ask ---
    monday = today - timedelta(days=today.weekday())
    next_monday = monday + timedelta(days=7)
    for m in take(r"下(?:个)?(?:周|星期|礼拜)([一二三四五六日天])"):
        dates.append(next_monday + timedelta(days=ZH_WEEKDAY[m.group(1)]))
    for m in take(r"(?:这|本)?(?:个)?(?:周|星期|礼拜)([一二三四五六日天])"):
        target = ZH_WEEKDAY[m.group(1)]
        ahead = (target - today.weekday()) % 7
        if ahead == 0:
            ask_date("是指今天还是下周？", "Today or next week?", today, today + timedelta(7))
        else:
            add_day(ahead)
    if take(r"\bnext week\b|下(?:个)?(?:周|星期|礼拜)"):
        ask_date("下周的哪一天？", "Which day next week?",
                 *[next_monday + timedelta(i) for i in range(5)])
    if take(r"\b(?:this |the |next )?weekend\b|周末"):
        saturday = today + timedelta((5 - today.weekday()) % 7)
        ask_date("周末的哪一天？", "Which day of the weekend?", saturday, saturday + timedelta(1))
    if take(r"\bnext month\b|下个?月(?!\d)|\bend of (?:the )?month\b|月底"):
        first_next = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
        ask_date("具体是哪一天？", "Which date exactly?", first_next - timedelta(1), first_next)
    if take(r"\bsoon\b|\blater\b|\bsometime\b|\bone of these days\b|改天|过几天|有空的时候|以后"):
        ask_date("什么时候？", "When exactly?", today, today + timedelta(1))

    for m in take(r"\b(next )?(?:on |this |by )?" + WEEKDAY_RE + r"\b"):
        target = [d[:3] for d in WEEKDAYS].index(m.group(2)[:3])
        ahead = (target - today.weekday()) % 7
        if m.group(1):
            first = today + timedelta(ahead or 7)
            ask_date("是哪一个？", "Which %s do you mean?" % WEEKDAYS[target].title(),
                     first, first + timedelta(7))
        elif ahead == 0:
            ask_date("是指今天还是下周？", "Today or next week?", today, today + timedelta(7))
        else:
            add_day(ahead)

    # --- times ---
    def add_time(hour, minute, half):
        """half is "am", "pm" or None (unstated)."""
        if hour > 23 or minute > 59:
            return
        if half == "pm" and hour < 12:
            hour += 12
        elif half == "am" and hour == 12:
            hour = 0
        elif half is None and 1 <= hour <= 12:
            options = [{"label": "%02d:%02d" % (h, minute), "value": "%02d:%02d" % (h, minute)}
                       for h in (hour % 12, hour % 12 + 12)]
            questions.append({"field": "due_time", "options": options, "text": say(
                "%d点是上午还是下午？" % hour, "Is %d:%02d in the morning or afternoon?"
                % (hour, minute))})
            return
        times.append("%02d:%02d" % (hour, minute))

    for m in take(r"(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上)?\s*" + ZH_NUM +
                  r"[点點时" + (":：" if zh else "") + r"](?:(半)|(一刻)|" + ZH_NUM + r"分?)?"):
        word = m.group(1)
        half = period
        if word:
            half = "am" if word in ("凌晨", "早上", "早晨", "上午") else "pm"
        hour = number(m.group(2))
        minute = 30 if m.group(3) else 15 if m.group(4) else number(m.group(5)) if m.group(5) else 0
        if word == "中午" and hour in (11, 12):
            half = None
            times.append("%02d:%02d" % (hour, minute))
            continue
        add_time(hour, minute, half)

    # Words such as "morning" set am/pm for a clock time elsewhere in the sentence.
    words = take(r"\b(?:in the |this )?(?:morning|afternoon|evening|night)\b|早上|早晨|上午|下午|傍晚|晚上")
    if words:
        period = "am" if re.search("morning|早|上午", words[0].group(0)) else "pm"
    for m in take(r"(?:\bat |\bby )?\b(\d{1,2})(?:[:.](\d{2}))? ?(a\.?m\.?|p\.?m\.?)(?![a-z])"):
        add_time(int(m.group(1)), int(m.group(2) or 0), "am" if m.group(3)[0] == "a" else "pm")
    for m in take(r"(?:\bat |\bby )?\b([01]?\d|2[0-3]):([0-5]\d)\b"):
        hour = int(m.group(1))
        leading_zero = m.group(1).startswith("0")
        add_time(hour, int(m.group(2)),
                 period or ("am" if leading_zero else None) if hour <= 12 else "pm")
    for m in take(r"\bat (\d{1,2})(?: o'?clock)?\b(?![./%-])"):
        add_time(int(m.group(1)), 0, period)
    if take(r"\b(?:at |by )?(?:noon|midday)\b|中午"):
        times.append("12:00")
    if take(r"\b(?:at |by )?midnight\b|半夜|午夜"):
        times.append("23:59")

    asked_time = any(q["field"] == "due_time" for q in questions)
    if period and not times and not asked_time:
        choices = ("08:00", "09:00", "10:00") if period == "am" else ("14:00", "18:00", "20:00")
        questions.append({"field": "due_time", "text": say("具体几点？", "What time exactly?"),
                          "options": [{"label": c, "value": c} for c in choices]
                          + [{"label": say("不设时间", "No time"), "value": ""}]})

    # --- combine ---
    unique_dates = sorted(set(dates))
    unique_times = sorted(set(times))
    due_date = due_time = ""
    asked_date = any(q["field"] == "due_date" for q in questions)
    if len(unique_dates) > 1:
        ask_date("提到了多个日期，用哪一个？", "I found more than one date. Which one?", *unique_dates)
    elif unique_dates and not asked_date:
        due_date = unique_dates[0].isoformat()
    if len(unique_times) > 1:
        questions.append({"field": "due_time", "text": say(
            "提到了多个时间，用哪一个？", "I found more than one time. Which one?"),
            "options": [{"label": t, "value": t} for t in unique_times]})
    elif unique_times:
        due_time = unique_times[0]

    asked_date = any(q["field"] == "due_date" for q in questions)
    clock = now.strftime("%H:%M")
    if due_time and not due_date and not asked_date:
        if due_time > clock:
            due_date = today.isoformat()
        else:
            ask_date("今天这个时间已经过了，哪一天？", "That time has passed today. Which day?",
                     today + timedelta(1))
    elif due_date and (due_date < today.isoformat()
                       or (due_date == today.isoformat() and due_time and due_time <= clock)):
        due_date = ""
        ask_date("这个时间已经过了，请选择新的日期。", "That is in the past. Which date?",
                 today + timedelta(1), today + timedelta(7))
    if not due_date and not due_time and not questions and re.search(r"remind|提醒", text, re.I):
        ask_date("什么时候提醒你？", "When should I remind you?", today, today + timedelta(1))

    # One question per field is enough.
    seen, unique_questions = set(), []
    for q in questions:
        if q["field"] not in seen:
            seen.add(q["field"])
            unique_questions.append(q)
    return {"due_date": due_date, "due_time": due_time, "questions": unique_questions,
            "spans": spans}
