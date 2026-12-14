"""Endpointing helpers — aadha sentence sun ke action mat lo.

Problem (Mexo, 2026-12-13): JARVIS kabhi aadhi baat sun ke hi kaam shuru
kar deta tha — user beech me saans lene ruka, aur command chal gayi.

Ye module sirf *helpers* deta hai; inhe mic/turn loop me lagana main.py ka
kaam hai (integration hook neeche docstring me). Do hisse hain:

1. `is_incomplete_sentence(text)` — transcript dekh ke batao ki baat
   adhoori lagti hai ya nahi. Hindi/Hinglish me adhoora sentence aksar
   in shabdon par rukta hai: "aur, phir, ko, me, se, ki, ka, ke, to,
   bhi, wala/wali, karke, liye..." — ya bina kisi verb ke khatm ho jata
   hai ("mujhe woh wali file..."). Devanagari bhi chalta hai.

2. Silence thresholds — poora sentence ho to chhoti chuppi (~700 ms) par
   bhej do; adhoora lage to zyada ruko (~1600 ms) taaki user baat poori
   kar sake; bahut lambi chuppi (~2500 ms) par bhi adhoora hai to guess
   mat karo, poochho ("ask_clarify").

MAIN.PY INTEGRATION HOOK (audio agent ne main.py nahi chhua):
    from core.endpointing import endpoint_decision
    # input_transcription chunks jod ke rakho; har ~100 ms tick par:
    decision = endpoint_decision(partial_text, silence_ms)
    if decision == "send":        # turn complete mano
        ...
    elif decision == "ask_clarify":   # "Sir, baat adhoori lagi, phir boliye?"
        ...
    # "wait" = abhi sunte raho, kuch mat karo.
    # NOTE: Gemini Live server-side VAD bhi turn decide karta hai; wahan
    # _tuning_config() me automatic_activity_detection ka silence_duration_ms
    # badha ke (jaise 1200-1500) is helper ko asar-daar banao, warna server
    # pehle hi turn band kar dega. Ye setting main.py me hai.
"""

from __future__ import annotations

import re

# ── Silence thresholds (ms) ───────────────────────────────────────────────
# Poora sentence: itni chuppi = baat khatm, bhej do.
SILENCE_MS_COMPLETE = 700
# Chhota pakka command ("ruko", "WhatsApp kholo"): aur jaldi.
SILENCE_MS_SHORT_COMMAND = 450
# Adhoora sentence: user soch raha hai / saans le raha hai — ruko.
SILENCE_MS_INCOMPLETE = 1600
# Adhoora + itni lambi chuppi: guess karne ke bajaye poochho.
SILENCE_MS_ASK_CLARIFY = 2500
# Isse zyada kabhi mat ruko (turn latka na rahe).
MAX_WAIT_MS = 3500
# Isse chhoti awaaz ko speech hi mat mano (khaansi / click).
MIN_SPEECH_MS = 250

# Sentence in shabdon par ruke to baat pakka adhoori hai.
_TRAILING_INCOMPLETE = {
    # Roman Hindi/Hinglish
    "aur", "phir", "fir", "ko", "me", "mein", "main", "se", "ki", "ka",
    "ke", "to", "toh", "bhi", "wala", "wali", "wale", "kar", "karke",
    "liye", "par", "pe", "ne", "tak", "baad", "pehle", "saath", "sath",
    "bina", "agar", "jab", "kyunki", "kyoki", "lekin", "magar", "ya",
    "woh", "wo", "yeh", "ye", "us", "is", "ek", "mera", "meri", "mere",
    "apna", "apni", "uska", "uski", "iska", "iski", "kuch", "koi",
    "usko", "isko", "jisko", "kisko", "usse", "isse", "jisse", "kisse",
    "usme", "isme", "jisme", "uspar", "ispar", "jo", "jis", "kis",
    "umm", "um", "hmm", "aa", "ah", "matlab", "jaise", "walaa",
    # English
    "and", "then", "to", "the", "a", "an", "of", "for", "with", "because",
    "if", "but", "or", "my", "your", "that", "this", "in", "on", "at",
    # Devanagari
    "और", "फिर", "को", "में", "से", "की", "का", "के", "तो", "भी",
    "वाला", "वाली", "करके", "लिए", "पर", "ने", "तक", "बाद", "अगर",
    "जब", "क्योंकि", "लेकिन", "या", "वह", "यह", "एक", "मेरा", "मेरी",
}

# Verb-ish shabd — inme se ek bhi ho to sentence ke poora hone ke chance
# zyada hain. List jaan-bujh ke badi hai: galti se "adhoora" keh ke user
# ko latkana, galti se jaldi bhej dene se kam bura hai, lekin har chhote
# command par 1.6 s rukna bhi bura hai.
_VERB_HINTS = {
    "karo", "kar", "kholo", "khol", "bhejo", "bhej", "batao", "bata",
    "dikhao", "dikha", "chalao", "chala", "band", "lagao", "laga",
    "bolo", "bol", "suno", "sun", "dekho", "dekh", "likho", "likh",
    "banao", "bana", "do", "de", "le", "lo", "ja", "jao", "aa", "aao",
    "hai", "hain", "tha", "thi", "chahiye", "sakte", "sakta", "sakti",
    "hoga", "hogi", "karna", "kholna", "bhejna", "chalana", "lagana",
    "ruko", "ruk", "chup", "bas", "stop", "play", "pause", "open",
    "close", "send", "tell", "show", "search", "find", "call", "set",
    "turn", "start", "check", "read", "write", "make", "delete",
    "करो", "खोलो", "भेजो", "बताओ", "दिखाओ", "चलाओ", "बंद", "लगाओ",
    "बोलो", "सुनो", "देखो", "लिखो", "बनाओ", "दो", "है", "हैं", "चाहिए",
    "रुको", "चुप", "बस",
}

# Pakke chhote command — verb ho ya na ho, ye poore hain.
_SHORT_COMMANDS = {
    "ruko", "ruk", "stop", "chup", "bas", "haan", "ha", "nahi", "na",
    "ok", "okay", "theek", "sahi", "cancel", "yes", "no", "रुको", "चुप",
    "बस", "हाँ", "नहीं",
}

_WORD_RE = re.compile(r"[^\w\u0900-\u097F]+", re.UNICODE)


def _words(text: str) -> list[str]:
    return [w for w in _WORD_RE.split((text or "").strip().lower()) if w]


def is_incomplete_sentence(text: str) -> bool:
    """True = baat adhoori lagti hai, abhi action mat lo, aur suno."""
    return not sentence_completeness(text)["complete"]


def sentence_completeness(text: str) -> dict:
    """{'complete': bool, 'reason': str, 'wait_ms': int}

    reason: 'empty' | 'trailing_word' | 'no_verb' | 'short_command' |
            'has_verb' | 'question' | 'ends_with_punctuation'
    """
    raw = (text or "").strip()
    words = _words(raw)
    if not words:
        return {"complete": False, "reason": "empty",
                "wait_ms": SILENCE_MS_INCOMPLETE}
    if len(words) <= 2 and words[-1] in _SHORT_COMMANDS:
        return {"complete": True, "reason": "short_command",
                "wait_ms": SILENCE_MS_SHORT_COMMAND}
    if words[-1] in _TRAILING_INCOMPLETE:
        return {"complete": False, "reason": "trailing_word",
                "wait_ms": SILENCE_MS_INCOMPLETE}
    if raw.endswith(("?", "।")):
        return {"complete": True, "reason": "question",
                "wait_ms": SILENCE_MS_COMPLETE}
    if any(w in _VERB_HINTS for w in words):
        wait = (SILENCE_MS_SHORT_COMMAND if len(words) <= 3
                else SILENCE_MS_COMPLETE)
        return {"complete": True, "reason": "has_verb", "wait_ms": wait}
    if len(words) >= 4:
        # Lambi baat, ek bhi verb nahi — beech me ruka hua lagta hai.
        return {"complete": False, "reason": "no_verb",
                "wait_ms": SILENCE_MS_INCOMPLETE}
    # 1-3 shabd, na trailing na verb ("WhatsApp", "Mexo Singh") — naam
    # ho sakta hai jiske baad command aayega; thoda ruko, phir bhej do.
    return {"complete": False, "reason": "no_verb",
            "wait_ms": SILENCE_MS_COMPLETE + 300}


def recommended_silence_ms(text: str) -> int:
    """Is transcript ke baad kitni chuppi par turn khatm mano."""
    return sentence_completeness(text)["wait_ms"]


def endpoint_decision(text: str, silence_ms: float) -> str:
    """'wait' | 'send' | 'ask_clarify' — main loop ke liye ek hi jawab.

    - Poora sentence + kaafi chuppi        -> 'send'
    - Adhoora + thodi chuppi               -> 'wait'  (user bol raha hai)
    - Adhoora + bahut lambi chuppi         -> 'ask_clarify' (guess mat karo)
    """
    info = sentence_completeness(text)
    if info["complete"]:
        return "send" if silence_ms >= info["wait_ms"] else "wait"
    if silence_ms >= MAX_WAIT_MS:
        return "ask_clarify"
    if silence_ms >= SILENCE_MS_ASK_CLARIFY:
        return "ask_clarify"
    if silence_ms >= info["wait_ms"] and info["reason"] == "no_verb" \
            and len(_words(text)) <= 3:
        return "send"          # chhota naam/shabd — aur latkana theek nahi
    return "wait"
