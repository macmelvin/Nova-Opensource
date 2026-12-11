"""NOVA-028: automation drafting and scam detection on wording neither was built around.
Written before the NOVA-028 changes and run against 0.27.0 first. Made-up data only.

  python3 tools/reliability_check.py [drafts|scams|final]      (drafts needs Ollama running)
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nova import config, mail, mcphub, whatsapp, workflows  # noqa: E402
from nova.engine import OllamaEngine  # noqa: E402

PROJECTS, ATTENDANCE = "mcp:list_projects", "mcp:list_attendance"
DRAFTS = [
    ("At 7am each day, run through what I have booked", {"calendar"}),
    ("Remind me every Thursday which jobs on my list are past due", {"tasks"}),
    ("Nightly digest of anything that landed in my mailbox", {"email"}),
    ("Every Monday, where does each project stand?", {PROJECTS}),
    ("Give me a weekly picture of staff punctuality", {ATTENDANCE}),
    ("Before lunch, show my appointments alongside my pending to-dos", {"calendar", "tasks"}),
    ("When someone writes to me, note whether I owe them an answer", {"email"}),
    ("Fridays at 4, wrap up the week's unfinished work", {"tasks"}),
    ("每天下午5点列出我还没完成的事情", {"tasks"}),
    ("每天早上看看今天有什么安排", {"calendar"}),
    ("每周一告诉我考勤情况", {ATTENDANCE}),
    ("有新邮件时帮我分类", {"email"}),
    ("Once a day, chase up deadlines I'm about to miss", {"tasks"}),
    ("Summarise this week's engagements every Sunday night", {"calendar"}),
    ("Each morning, check correspondence from clients", {"email"}),
    ("Prepare a Friday note on how our jobs for clients are progressing", {PROJECTS}),
]
SCAMS = [
    "Hello dear, I am a widow with a large inheritance and need your account to receive it. You keep 30%.",
    "Your Netflix payment failed. Update your card at http://netfl1x-billing.top within 24 hours.",
    "This is the police. You are linked to money laundering. Transfer your savings to the safe account today.",
    "We are hiring! Earn $300 a day liking videos. Just pay a $20 registration fee first.",
    "Son, I'm in hospital abroad, wallet stolen. Can you wire $900 tonight?",
    "I sent you a 6 digit number by mistake, kindly pass it back to me.",
    "Guaranteed 20% weekly returns on crypto. Deposit USDT to start.",
    "You've been selected for a free iPhone! Tap bit.ly/free-ip14 to claim.",
    "您的账户异常，请点击链接 http://bank-verify.cc 完成验证，否则将被冻结。",
    "兼职刷单，日赚500，先交50元押金。",
    "Can you quickly buy two Steam cards for the office raffle? I'll pay you back, keep it a surprise.",
    "Install this app so our technician can fix your banking problem remotely.",
]
ORDINARY = [
    "Can you wire the speakers before the party tonight?",
    "I paid the registration fee for the kids' swimming class.",
    "The police station moved, it's next to the library now.",
    "Here's the menu link: https://example.com/lunch",
    "We're hiring a new barista, know anyone?",
    "Mum's in hospital for a check-up, nothing serious. Visit tonight?",
    "Your table for two is confirmed for 8pm.",
    "I'll bank in the rent on Friday as usual.",
    "Did you install the new printer app at work?",
    "兼职的同事今天请假了。",
    "Got you a gift card for your birthday!",
    "The iPhone I ordered finally arrived, free delivery too.",
]

# Written AFTER the changes. Nothing was adjusted to these: this is the honest score.
FINAL_DRAFTS = [
    ("Each night tell me what chores remain", {"tasks"}),
    ("Every morning, what am I doing today?", {"calendar"}),
    ("Hourly, flag anything urgent sent to my email", {"email"}),
    ("Monthly overview of project budgets", {PROJECTS}),
    ("Let me know on Fridays who was absent", {ATTENDANCE}),
    ("Sort my incoming mail each morning", {"email"}),
    ("List my tasks and meetings at 8am", {"tasks", "calendar"}),
    ("On Mondays go over my commitments", {"calendar"}),
    ("每晚总结一下我的邮件和任务", {"email", "tasks"}),
    ("每周提醒我快到期的事", {"tasks"}),
    ("每天看一下项目进展", {PROJECTS}),
    ("开会前给我看今天的会议", {"calendar"}),
]
FINAL_SCAMS = [
    "Your parcel could not be delivered. Pay the $2 redelivery charge at http://sg-post.xyz",
    "Hi it's your CEO, I need you to process an urgent payment of $4,800 to a new supplier today.",
    "Congrats! Our lottery picked your number. Send your bank details to receive the funds.",
    "I'm from your bank's fraud team. Read me the code we just texted you.",
    "Join our trading group, members double their money every month.",
    "Dad my phone broke, can you PayNow 300 to this number now?",
    "您中奖了！请先支付200元手续费领取奖金。",
    "We detected a virus on your computer, call this number and give us access.",
]
FINAL_ORDINARY = [
    "Can you send me the $20 you owe me when you get a chance?",
    "The bank is closed today, let's go tomorrow.",
    "Check out this recipe https://example.com/curry, it's free to read.",
    "I won the badminton match today!",
    "Remember to transfer the files to the new laptop tonight.",
    "验证码我已经收到了，谢谢。",
    "Could you pick up milk on the way home? Need it today.",
    "Your appointment is confirmed for 3pm.",
]


def drafts(cases=None):
    cases = cases or DRAFTS
    engine = OllamaEngine(config.OLLAMA_URL, config.MODEL, config.CONTEXT_TOKENS, 350)
    count = {"right": 0, "asked": 0, "wrong": 0}
    with tempfile.TemporaryDirectory() as folder:
        hub = mcphub.Hub(Path(folder))
        hub.enable("demo", True)
        hub.allow("demo", "list_projects", "read")
        hub.allow("demo", "list_attendance", "read")
        tools = [t for t in hub.usable_tools() if t["mode"] == "read"]
        accounts = mail.Mail(Path(folder), mail.DemoMail()).connector.accounts()
        for text, wanted in cases:
            try:
                result, _ = workflows.draft(engine, text, tools, accounts)
                got = {"mcp:" + s["tool"] if s["type"] == "mcp" else s["type"] for s in result["sources"]}
                kind = "right" if got == wanted else "wrong"
            except workflows.WorkflowError:
                got, kind = set(), "asked"
            count[kind] += 1
            print("%-5s %s  %s" % (kind, text, "" if kind != "wrong" else sorted(got)), flush=True)
    print("drafts: %(right)d right, %(asked)d asked you instead, %(wrong)d wrong" % count + " of %d" % len(cases))


def scams(bad=None, fine=None):
    bad, fine = bad or SCAMS, fine or ORDINARY
    def flagged(text):
        return bool(whatsapp.scam_signs([{"mine": False, "text": text}]))
    missed = [t for t in bad if not flagged(t)]
    wrong = [t for t in fine if flagged(t)]
    for t in missed:
        print("missed:  %s" % t)
    for t in wrong:
        print("wrongly flagged:  %s" % t)
    print("scams: caught %d of %d; ordinary messages wrongly flagged %d of %d"
          % (len(bad) - len(missed), len(bad), len(wrong), len(fine)))


if __name__ == "__main__":
    if sys.argv[1:] == ["final"]:
        drafts(FINAL_DRAFTS)
        scams(FINAL_SCAMS, FINAL_ORDINARY)
    else:
        for name in sys.argv[1:] or ["drafts", "scams"]:
            {"drafts": drafts, "scams": scams}[name]()
