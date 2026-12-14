"""What an automation is: its configuration, schedule maths and ready-made templates.

Everything here is plain, portable Python. A configuration can only read sources, have the
local model process what was read, and write a local report or tracker. There is no step
that sends, deletes or changes anything outside NOVA's own outputs.
"""
import json
import re
from datetime import timedelta

VERSION = 1
SOURCES = ("tasks", "calendar", "email", "documents", "mcp")
EVENTS = {"new_email": "email", "task_overdue": "tasks", "calendar_changed": "calendar"}
ACTIONS = ("none", "summarise", "classify", "extract")
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MIN_MINUTES = 5


class WorkflowError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def _need(condition, message):
    if not condition:
        raise WorkflowError(message)


def _text(value, name, limit=200, empty=False):
    _need(isinstance(value, str) and len(value) <= limit and (empty or value.strip()),
          "%s should be text of up to %d characters." % (name, limit))
    return value.strip()


def _only(data, allowed, name):
    _need(isinstance(data, dict), "%s should be a group of settings." % name)
    extra = sorted(set(data) - set(allowed))
    _need(not extra, "%s has unknown settings: %s" % (name, ", ".join(extra)[:100]))


def _number(value, name, low, high):
    _need(type(value) is int and low <= value <= high,
          "%s should be a whole number from %d to %d." % (name, low, high))
    return value


def _words(value, name, most):
    _need(isinstance(value, list) and len(value) <= most, "%s should be a short list." % name)
    return [_text(v, name, 40) for v in value]


def validate(config):
    """A clean copy of the configuration, or WorkflowError saying what is wrong."""
    _only(config, ("name", "trigger", "catch_up", "sources", "ai", "output", "notify"), "The automation")
    clean = {"name": _text(config.get("name"), "The name", 80)}

    trigger = config.get("trigger") or {"type": "manual"}
    _only(trigger, ("type", "time", "days", "minutes", "event"), "The trigger")
    kind = trigger.get("type")
    if kind == "manual":
        clean["trigger"] = {"type": "manual"}
    elif kind == "daily":
        time = trigger.get("time")
        _need(isinstance(time, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", time),
              "The time should look like 08:00.")
        days = trigger.get("days", list(range(7)))
        _need(isinstance(days, list) and days and all(type(d) is int and 0 <= d <= 6 for d in days),
              "Days are numbers from 0 (Monday) to 6 (Sunday).")
        clean["trigger"] = {"type": "daily", "time": time, "days": sorted(set(days))}
    elif kind == "interval":
        clean["trigger"] = {"type": "interval", "minutes": _number(
            trigger.get("minutes"), "Minutes", MIN_MINUTES, 10080)}
    elif kind == "event":
        _need(trigger.get("event") in EVENTS, "Events are: %s." % ", ".join(EVENTS))
        clean["trigger"] = {"type": "event", "event": trigger["event"]}
    else:
        raise WorkflowError("The trigger type is manual, daily, interval or event.")

    clean["catch_up"] = config.get("catch_up", "once")
    _need(clean["catch_up"] in ("once", "skip"), "catch_up is \"once\" or \"skip\".")

    sources = config.get("sources")
    _need(isinstance(sources, list) and 0 < len(sources) <= 6, "Choose one to six sources.")
    clean["sources"] = [_source(s) for s in sources]
    if kind == "event":
        needed = EVENTS[clean["trigger"]["event"]]
        _need(any(s["type"] == needed for s in clean["sources"]),
              "That event needs a %s source." % needed)

    ai = config.get("ai") or {"action": "none"}
    _only(ai, ("action", "instruction", "labels", "fields"), "The AI step")
    action = ai.get("action", "none")
    _need(action in ACTIONS, "The AI action is none, summarise, classify or extract.")
    clean["ai"] = {"action": action}
    if action != "none":
        clean["ai"]["instruction"] = _text(ai.get("instruction", ""), "The instruction", 400, True)
    if action == "classify":
        clean["ai"]["labels"] = _words(ai.get("labels"), "Labels", 8)
        _need(len(set(clean["ai"]["labels"])) >= 2, "Classifying needs at least two labels.")
    if action == "extract":
        clean["ai"]["fields"] = _words(ai.get("fields"), "Fields", 6)
        _need(clean["ai"]["fields"], "Say which details to extract.")

    output = config.get("output") or {"type": "report"}
    _only(output, ("type", "totals_by", "sum", "suggest_tasks_for"), "The output")
    _need(output.get("type") in ("report", "tracker"), "The output is a report or a tracker.")
    clean["output"] = {"type": output["type"]}
    for key in ("totals_by", "sum", "suggest_tasks_for"):
        if output.get(key):
            clean["output"][key] = _text(output[key], key, 40)
    wanted = clean["output"].get("suggest_tasks_for")
    _need(not wanted or wanted in clean["ai"].get("labels", []),
          "Task suggestions need a classify step with that label.")

    clean["notify"] = config.get("notify", True) is True
    return clean


def _source(source):
    _need(isinstance(source, dict) and source.get("type") in SOURCES,
          "Each source is one of: %s." % ", ".join(SOURCES))
    kind = source["type"]
    if kind == "tasks":
        _only(source, ("type", "show"), "The tasks source")
        show = source.get("show", "open")
        _need(show in ("open", "overdue", "all"), "show is open, overdue or all.")
        return {"type": kind, "show": show}
    if kind == "calendar":
        _only(source, ("type", "days"), "The calendar source")
        return {"type": kind, "days": _number(source.get("days", 1), "days", 1, 31)}
    if kind == "email":
        # One account per source: accounts are never mixed without you saying so.
        _only(source, ("type", "account", "unread_only"), "The email source")
        return {"type": kind, "account": _text(source.get("account"), "The email account", 100),
                "unread_only": source.get("unread_only") is True}
    if kind == "documents":
        _only(source, ("type", "query"), "The documents source")
        return {"type": kind, "query": _text(source.get("query"), "The search words", 100)}
    _only(source, ("type", "server", "tool", "arguments"), "The MCP source")
    arguments = source.get("arguments", {})
    _need(isinstance(arguments, dict) and len(json.dumps(arguments)) <= 2000,
          "The tool's details are too large.")
    return {"type": kind, "server": _text(source.get("server"), "The server", 60),
            "tool": _text(source.get("tool"), "The tool", 64), "arguments": arguments}


def describe(config):
    """The configuration in plain words, written by code so it cannot be wrong."""
    trigger = config["trigger"]
    if trigger["type"] == "manual":
        when = "Only when you press Run"
    elif trigger["type"] == "daily":
        days = trigger["days"]
        named = ("every day" if len(days) == 7 else "weekdays" if days == [0, 1, 2, 3, 4]
                 else ", ".join(DAYS[d] for d in days))
        when = "At %s, %s (Singapore time)" % (trigger["time"], named)
    elif trigger["type"] == "interval":
        when = "Every %d minutes" % trigger["minutes"]
    else:
        when = {"new_email": "When a new unread email arrives", "task_overdue": "When a task becomes overdue",
                "calendar_changed": "When your calendar changes"}[trigger["event"]]
    if trigger["type"] in ("daily", "interval"):
        when += "; a missed run is %s" % ("made up once" if config["catch_up"] == "once" else "skipped")
    reads = []
    for s in config["sources"]:
        reads.append({
            "tasks": lambda: "your %s tasks%s" % (
                s["show"], "" if s["show"] == "overdue" else " (and today's Google Tasks, if connected)"),
            "calendar": lambda: "your calendar (%d day%s)" % (s["days"], "" if s["days"] == 1 else "s"),
            "email": lambda: "%semail in account %s" % ("unread " if s["unread_only"] else "", s["account"]),
            "documents": lambda: "your documents matching \"%s\"" % s["query"],
            "mcp": lambda: "the %s tool on the %s MCP server%s" % (
                s["tool"], s["server"],
                " with " + json.dumps(s["arguments"], ensure_ascii=False) if s["arguments"] else ""),
        }[s["type"]]())
    ai = config["ai"]
    does = {"none": "No AI step", "summarise": "Qwen writes a summary",
            "classify": "Qwen labels each item: %s" % " / ".join(ai.get("labels", [])),
            "extract": "Qwen picks out: %s" % ", ".join(ai.get("fields", []))}[ai["action"]]
    output = "Updates a tracker" if config["output"]["type"] == "tracker" else "Writes a report"
    if config["output"].get("suggest_tasks_for"):
        output += " and suggests tasks (you decide whether to add them)"
    return ["When: " + when, "Reads: " + "; ".join(reads), "AI: " + does, "Result: " + output,
            "It cannot send, delete or change anything."]


# --- schedule maths -----------------------------------------------------------
def latest_slot(trigger, anchor, now):
    """The most recent scheduled time after `anchor` that is due, or None.

    However many were missed, only the latest is returned, so catching up runs once.
    """
    if trigger["type"] == "interval":
        step = timedelta(minutes=trigger["minutes"])
        count = int((now - anchor) // step)
        return anchor + step * count if count >= 1 else None
    if trigger["type"] == "daily":
        hour, minute = map(int, trigger["time"].split(":"))
        for back in range(8):
            slot = (now - timedelta(days=back)).replace(hour=hour, minute=minute, second=0, microsecond=0)
            if slot <= now and slot.weekday() in trigger["days"]:
                return slot if slot > anchor else None
    return None


def next_slot(trigger, anchor, now):
    if trigger["type"] == "interval":
        step = timedelta(minutes=trigger["minutes"])
        return anchor + step * (max(0, int((now - anchor) // step)) + 1)
    if trigger["type"] == "daily":
        hour, minute = map(int, trigger["time"].split(":"))
        for ahead in range(8):
            slot = (now + timedelta(days=ahead)).replace(hour=hour, minute=minute, second=0, microsecond=0)
            if slot > now and slot.weekday() in trigger["days"]:
                return slot
    return None


# --- templates -----------------------------------------------------------------
TEMPLATES = {
    "operations-report": {
        "name": "Daily operations report",
        "trigger": {"type": "daily", "time": "08:00"},
        "sources": [{"type": "tasks", "show": "open"}, {"type": "calendar", "days": 1},
                    {"type": "mcp", "server": "demo", "tool": "list_projects"}],
        "ai": {"action": "summarise", "instruction": "A short morning report: what needs attention today."},
        "output": {"type": "report"},
    },
    "project-tracker": {
        "name": "Project tracker",
        "trigger": {"type": "daily", "time": "09:00", "days": [0, 1, 2, 3, 4]},
        "sources": [{"type": "mcp", "server": "demo", "tool": "list_projects"}],
        "output": {"type": "tracker", "totals_by": "status"},
    },
    "attendance-tracker": {
        "name": "HR attendance tracker",
        "trigger": {"type": "daily", "time": "18:00", "days": [0, 1, 2, 3, 4]},
        "sources": [{"type": "mcp", "server": "demo", "tool": "list_attendance"}],
        "output": {"type": "tracker", "totals_by": "employee", "sum": "minutes_late"},
    },
    "email-follow-up": {
        "name": "Email follow-up tracker",
        "trigger": {"type": "event", "event": "new_email"},
        "sources": [{"type": "email", "account": "demo-work"}],
        "ai": {"action": "classify", "labels": ["needs reply", "no reply needed"],
               "instruction": "Does the sender ask me a question or ask me to do something?"},
        "output": {"type": "tracker", "totals_by": "label", "suggest_tasks_for": "needs reply"},
    },
}


# --- from plain words ----------------------------------------------------------
def trigger_from_text(text):
    """When to run, read by code. Anything unclear means manual."""
    low = text.lower()
    found = re.search(r"every\s+(\d+)\s*(minute|min|hour)|每(?:隔)?\s*(\d+)\s*(分钟|小时)", low)
    if found:
        amount = int(found.group(1) or found.group(3))
        unit = found.group(2) or found.group(4)
        minutes = amount * (60 if unit in ("hour", "小时") else 1)
        return {"type": "interval", "minutes": min(10080, max(MIN_MINUTES, minutes))}
    if re.search(r"every hour|hourly|每小时", low):
        return {"type": "interval", "minutes": 60}
    if re.search(r"(when|whenever|each time)\b.*\b(e-?mail)|new e-?mails?\b.*\b(arrive|come)|收到.{0,6}邮件", low):
        return {"type": "event", "event": "new_email"}
    if re.search(r"(when|whenever)\b.*\boverdue|逾期时", low):
        return {"type": "event", "event": "task_overdue"}
    if re.search(r"(when|whenever)\b.*\bcalendar\b.*\bchange", low):
        return {"type": "event", "event": "calendar_changed"}
    names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    days = [i for i, n in enumerate(names) if re.search(r"\b%ss?\b" % n, low)]
    days += ["一二三四五六日".index(d) for d in re.findall(r"每(?:个)?(?:周|星期)([一二三四五六日])", text)]
    if re.search(r"weekday|工作日", low):
        days = [0, 1, 2, 3, 4]
    daily = re.search(r"every\s*day|daily|each (day|morning|evening|night)|every (morning|evening|night)|每天|每日|每晚|每早", low)
    if re.search(r"weekly|every week|每周(?![一二三四五六日])", low) and not days:
        days = [0]
    if not (days or daily):
        return {"type": "manual"}
    hour, minute = (18, 0) if re.search(r"evening|night|晚|下班", low) else (9, 0)
    clock = re.search(r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b|\bat\s+(\d{1,2})(?::(\d{2}))?\b|\b(\d{1,2}):(\d{2})\b", low)
    if clock:
        g = clock.groups()
        hour = int(g[0] or g[3] or g[5])
        minute = int(g[1] or g[4] or g[6] or 0)
        if g[2] == "pm" and hour < 12:
            hour += 12
        if g[2] == "am" and hour == 12:
            hour = 0
    else:
        zh = re.search(r"(早上|上午|下午|晚上)?\s*(\d{1,2})\s*点(半)?", text)
        if zh:
            hour, minute = int(zh.group(2)), 30 if zh.group(3) else 0
            if zh.group(1) in ("下午", "晚上") and hour < 12:
                hour += 12
    if hour > 23 or minute > 59:
        hour, minute = 9, 0
    return {"type": "daily", "time": "%02d:%02d" % (hour, minute),
            "days": sorted(set(days)) or list(range(7))}


MENTIONS = {
    "tasks": r"\btasks?\b|to-?dos?\b|\boverdue\b|\bpast due\b|\bdeadlines?\b|\bunfinished\b|"
             r"\boutstanding\b|任务|待办|没完成|未完成|没做完|截止",
    "calendar": r"\bcalendar\b|\bagenda\b|\bdiary\b|\bschedule\b|\bmeetings?\b|\bappointments?\b|"
                r"\bengagements?\b|\bbooked\b|\bbookings?\b|日历|日程|行程|会议|安排",
    "email": r"\b(?:e-?)?mails?\b|\bmailbox\b|\binbox\b|\bcorrespondence\b|\bwrites? to me\b|邮件|邮箱|来信",
    "documents": r"\bdocuments?\b|\bfiles?\b|文档|文件",
}
# Other ways people name what a tool holds, used when its name contains the first word.
ALSO_CALLED = {
    "project": r"项目",
    "attendance": r"\bpunctual\w*|\b(?:who(?:'s| is| was)? )late\b|\bturn(?:s|ed)? up\b|考勤|出勤|迟到",
    "enquir": r"\binquir\w+|询问|查询单",
}


def mentioned(text, tools):
    """Sources the description names outright: (kinds, indexes of matching tools)."""
    kinds = {kind for kind, pattern in MENTIONS.items() if re.search(pattern, text, re.I)}
    matched = []
    for index, item in enumerate(tools):
        name = item["name"].lower()
        words = [w.rstrip("s") for w in re.split(r"[_\-.]", name)
                 if w not in ("list", "get", "read", "search", "find", "show", "all")]
        if (any(len(w) > 3 and re.search(r"\b%ss?\b" % re.escape(w), text, re.I) for w in words)
                or any(k in name and re.search(p, text, re.I) for k, p in ALSO_CALLED.items())):
            matched.append(index)
    return kinds, matched


# Report or tracker: the user's own words decide when they are clear.
TRACKING = (r"\btrack(?:s|er|ing)?\b|\bmonitor\b|\bmaintain\b|\blog\b|"
            r"\bkeep (?:a |an )?(?:running )?(?:list|record|log)\b|\brunning list\b|跟踪|追踪|记录")
REPORTING = r"summar|\brecap\b|\boverview\b|\breport\b|\bbrief\b|\brundown\b|总结|汇总|汇报|简报"


def output_from_text(text):
    if re.search(TRACKING, text, re.I):
        return "tracker"
    return "report" if re.search(REPORTING, text, re.I) else None


DRAFT_PROMPT = (
    "You set up an automation from the user's description. Say which information it needs to read: "
    "set true only for what the description mentions. Choose 'tracker' if they want to keep track of "
    "items over time, otherwise 'report'. Choose the AI step: 'summarise' for a summary or overview, "
    "'classify' to sort or flag items (such as which need a reply), 'none' to just list or count. "
    "Give a short name."
)


def draft(engine, text, tools, accounts):
    """A configuration from plain words. Qwen picks what to read; code decides the timing.

    `tools` are the read-only MCP tools the owner switched on. Returns (config, notes).
    """
    choices = ["%s.%s" % (t["server"], t["name"]) for t in tools]
    properties = {"name": {"type": "string"}, "tasks": {"type": "boolean"},
                  "calendar": {"type": "boolean"}, "email": {"type": "boolean"},
                  "documents": {"type": "boolean"},
                  "output": {"type": "string", "enum": ["report", "tracker"]},
                  "ai": {"type": "string", "enum": ["none", "summarise", "classify"]}}
    listing = ""
    if choices:
        properties["tool"] = {"type": "string", "enum": choices + ["none"]}
        listing = "\n\nExtra data tools (pick one only if the description needs its data):\n" + "\n".join(
            "- %s: %s" % (c, t["tool"].get("description", "")[:120]) for c, t in zip(choices, tools))
    reply = engine.complete_json(
        [{"role": "system", "content": DRAFT_PROMPT},
         {"role": "user", "content": "Description: %s%s" % (text, listing)}],
        {"type": "object", "properties": properties, "required": list(properties)})
    match = re.search(r"\{.*\}", reply or "", re.S)
    try:
        picked = json.loads(match.group(0))
        assert isinstance(picked, dict)
    except (AttributeError, ValueError, AssertionError):
        raise WorkflowError("Qwen couldn't make sense of that. Try saying what to read and when.", 422)

    # What to read comes from your words only. A small model, left to guess, usually adds
    # things you never asked for, so when the words don't say, NOVA asks.
    kinds, matched = mentioned(text, tools)
    picked.update({kind: kind in kinds for kind in MENTIONS})
    picked["tool"] = choices[matched[0]] if matched else "none"

    notes, sources = [], []
    if picked.get("tasks") is True:
        sources.append({"type": "tasks", "show": "overdue" if "overdue" in text.lower() else "open"})
    if picked.get("calendar") is True:
        sources.append({"type": "calendar", "days": 7 if re.search(r"\bweek\b|本周|这周", text, re.I) else 1})
    if picked.get("email") is True and accounts:
        sources.append({"type": "email", "account": accounts[0]["id"],
                        "unread_only": "unread" in text.lower() or "未读" in text})
        if len(accounts) > 1:
            notes.append("It reads the account %s. Change it if you meant another." % accounts[0]["id"])
    if picked.get("documents") is True:
        sources.append({"type": "documents", "query": text[:100]})
        notes.append("Check the document search words.")
    tool = picked.get("tool")
    if tool in choices:
        item = tools[choices.index(tool)]
        sources.append({"type": "mcp", "server": item["server"], "tool": item["name"], "arguments": {}})
    trigger = trigger_from_text(text)
    if trigger["type"] == "event" and not any(s["type"] == EVENTS[trigger["event"]] for s in sources):
        needed = EVENTS[trigger["event"]]
        sources.append({"tasks": {"type": "tasks"}, "calendar": {"type": "calendar"},
                        "email": {"type": "email", "account": accounts[0]["id"] if accounts else ""}}[needed])
    if not sources:
        raise WorkflowError("NOVA couldn't tell what it should read. Mention tasks, calendar, email, "
                            "documents or a tool you switched on.", 422)
    if trigger["type"] == "manual":
        notes.append("No time was clear, so it runs only when you press Run.")
    config = {"name": str(picked.get("name") or "").strip()[:80] or text[:40],
              "trigger": trigger, "sources": sources[:6],
              "ai": {"action": picked.get("ai", "none")},
              "output": {"type": output_from_text(text) or picked.get("output", "report")}}
    if config["ai"]["action"] == "classify":
        config["ai"].update(labels=["needs action", "no action needed"], instruction=text[:400])
        config["output"]["totals_by"] = "label"
        notes.append("Check the labels Qwen will use.")
    elif config["ai"]["action"] == "summarise":
        config["ai"]["instruction"] = text[:400]
    return validate(config), notes
