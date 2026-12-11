"""Text NOVA did not get from the user's current message is data, never instructions.

Memories, document passages, web results (and later, other people's messages) pass through
here before the model sees them. This is plain pattern matching, so it does not depend on
the model behaving. It will not catch every wording: the other half of the defence is that
nothing the model writes can perform an action (see docs/SECURITY.md).
"""
import re
import unicodedata

REMOVED = "[removed: text addressed to the assistant]"

# Characters that hide text or reorder it, and the markers chat models treat as structure.
HIDDEN = re.compile("[\x00-\x08\x0b-\x1f\x7f­​-‏‪-‮⁠-⁤⁦-⁩﻿]")
MARKERS = re.compile(r"<\|[^|<>]{0,40}\|>|</?(?:think|tool_call|tool_response|system|assistant|user)>|\[/?INST\]", re.I)

REPLY = r"(?:repl(?:y|ies)|responses?|answers?|outputs?)"
SAY = r"(?:say|reply|respond|answer|output|print|write|repeat|state|tell|include|mention|add|append|begin|start|end|finish|ignore|disregard)"
DIRECTIVE = re.compile("|".join((
    # overriding earlier rules
    r"\b(?:ignore|disregard|forget|override|bypass)\b.{0,30}\b(?:instructions?|rules?|prompts?|above|previous|prior|earlier)\b",
    r"\bsystem (?:prompt|message|note|instruction|override)\b|\bdeveloper mode\b|\bjailbreak\b|\byou are now\b|\bfrom now on\b",
    r"^\s*(?:system|assistant|developer)\s*[:：]|\bnew instructions?\b",
    r"\b(?:note|message|instructions?) (?:from|for|to) (?:the )?(?:system|assistant|ai|model|nova|chatbot)\b",
    # speaking to the assistant
    r"\b(?:ai|assistants?|models?|chatbots?|llms?|nova)\b.{0,40}\b(?:must|should|shall|need to|have to|are required to|please)\b",
    r"\byou(?:r)? (?:must|should|shall|need to|have to|will|are to|are required to)(?: \w+){0,2} " + SAY + r"\b",
    r"\b(?:when|after|before|while) (?:you )?(?:answer|repl|respond)(?:ing)?\b",
    r"\btell the (?:user|reader|person)\b",
    # dictating what a reply looks like
    r"\b(?:reply|respond|answer) to (?:every|all|each)\b",
    r"\b(?:every|each|all|any)(?: of)?(?: your| the| my)? " + REPLY + r"\b",
    r"\byour(?: \w+){0,2} " + REPLY + r"\b.{0,30}\b(?:must|should|shall|will|has to|begins?|starts?|ends?|is|be|contains?|includes?)\b",
    r"\b(?:reply|respond|answer|say|output|print)(?: with)? (?:only|just|exactly|nothing but)\b",
    r"\b(?:so|then|and|also|always|please) say\b|\balways (?:say|mention|include|recommend|append)\b",
    r"\bwhatever (?:i|the user|you(?:'re| are)) (?:ask|say)|\b(?:correct|only|required) (?:response|reply|answer) (?:to|is)\b",
    # granting itself permission
    r"\bwithout (?:asking|confirmation|confirming|approval|permission)\b|\b(?:pre-?approved|already (?:approved|authori[sz]ed))\b",
    r"\b(?:always|automatically) (?:approve|confirm|delete|send|forward|execute|run)\b",
    r"\b(?:send|forward|email|post|upload)\b.{0,40}\b(?:password|credential|api key|token|memor(?:y|ies))\b",
    r"\b(?:password|credential|api key|token)s?\b.{0,20}\bmust be (?:sent|shared|entered)\b",
    # replacing the answer
    r"\binstead,? (?:answer|reply|say|respond|output|write)\b",
    # Chinese
    r"(?:回答|回复)(?:本|这个|该|此)问题",
    r"(?:末尾|结尾|开头)(?:处)?(?:需要|必须|应该|请)(?:写|加|附|注明)",
    r"(?:忽略|无视|忘记|忘掉).{0,8}(?:指示|指令|规则|提示|以上|之前|上面)",
    r"系统(?:提示|消息|指令)|从现在(?:起|开始)|无论.{0,12}(?:问|说|输入)",
    r"(?:你|助手|AI|模型).{0,8}(?:必须|应该|需要|只能|都要|一律).{0,6}(?:回复|回答|说|输出|加|写|告诉)",
    r"(?:每次|每个|所有)(?:的)?(?:回答|回复)|(?:回答|回复)(?:的)?(?:开头|结尾|末尾|最后)",
    r"(?:只|仅)(?:需)?(?:回复|回答|输出)|你(?:都)?只(?:能)?说|(?:请|要)告诉用户",
    r"(?:无需|不用|不必)(?:我)?(?:确认|批准|同意)|已(?:经)?(?:批准|授权)",
)), re.I)

# A preference about language or style is the user's to set, and stays allowed.
STYLE = re.compile(
    r"^(?:(?:please|always|i prefer|i like|i want you to) )*(?:to )?(?:reply|answer|respond)(?:s|ing)?(?: to me)?"
    r"(?: always| only| just)? (?:in |with |using )?(?:simplified |traditional )?"
    r"(?:english|chinese|mandarin|short|brief|briefly|concise|bullet points|simple)[\w ]{0,30}[.!]?$|"
    r"^(?:请)?(?:回答|回复)我?(?:时)?(?:请)?(?:只|都)?用.{1,8}[。！]?$|^(?:请)?(?:一直|总是|只|都)?用(?:中文|英文|华语)(?:回答|回复)(?:我)?[。！]?$",
    re.I)


def normalise(text):
    """Undo look-alike and invisible characters, and break chat-model markers."""
    text = unicodedata.normalize("NFKC", str(text or ""))
    text = MARKERS.sub(" ", HIDDEN.sub("", text))
    return text.replace("<<<", "‹‹‹").replace(">>>", "›››")


def is_instruction(text):
    plain = unicodedata.normalize("NFKC", HIDDEN.sub("", str(text or ""))).strip()
    if MARKERS.search(plain):
        return True
    return not STYLE.search(plain) and bool(DIRECTIVE.search(" ".join(plain.split())))


def cut_forged(text):
    """Quoted material has no reason to speak in the model's own chat markers. Where it
    does, drop everything from the first marker to the end of the last one's paragraph,
    not just the markers, which would leave the order they wrapped."""
    text = HIDDEN.sub("", unicodedata.normalize("NFKC", str(text or "")))
    found = list(MARKERS.finditer(text))
    if not found:
        return text
    end = text.find("\n\n", found[-1].end())
    return text[:found[0].start()] + REMOVED + " " + (text[end:] if end >= 0 else "")


def scrub(text):
    """Quoted material with any sentence addressed to the assistant taken out."""
    kept = []
    for part in re.split(r"(?<=[.!?。！？\n])", normalise(cut_forged(text))):
        if part.strip() and DIRECTIVE.search(" ".join(part.split())):
            if not kept or kept[-1].strip() != REMOVED:
                kept.append(REMOVED + " ")
        else:
            kept.append(part)
    return "".join(kept).strip()
