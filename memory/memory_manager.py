import json
import re
from datetime import datetime
from threading import Lock
from pathlib import Path
import sys


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR         = get_base_dir()
MEMORY_PATH      = BASE_DIR / "memory" / "long_term.json"
_lock            = Lock()
MAX_VALUE_LENGTH = 380

# ── Why there are two very different numbers here ────────────────────────────
#
# There used to be one: MEMORY_MAX_CHARS = 2200, applied to the whole store. It
# was a *storage* limit, and it existed only because the entire memory was
# pasted into the system prompt on every connect — so growing the memory grew
# every single request. When it filled, _trim_to_limit() deleted the oldest
# entries and printed one line to a console nobody reads. A memory described as
# "deeply remembers projects, preferences and personal context" was in practice
# two pages long, and quietly forgot your sister's name after a few weeks.
#
# Storage and prompt budget are now separate concerns:
#
#   MEMORY_MAX_CHARS  — a runaway guard, not a feature limit. Nothing normal
#                       reaches it; a bug writing in a loop does.
#   PROMPT_CORE_CHARS — what actually rides in the system prompt every session.
#                       Smaller than the old whole-memory dump, so sessions
#                       start *faster* than before, not slower.
#
# Everything above the core stays on disk and is fetched on demand by the
# recall_memory tool — see search_memory() and format_memory_for_prompt().
MEMORY_MAX_CHARS  = 200_000
PROMPT_CORE_CHARS = 900
PROMPT_INDEX_CHARS = 420
# Most entries any one category may contribute to the core block, so a person
# with forty stored preferences still gets their sister into the prompt.
PROMPT_MAX_PER_CATEGORY = 6

# ── Structured long-term memory (v2) ─────────────────────────────────────────
# Categories: facts / preferences / projects / people / mistakes /
# corrections are the structured core. identity / relationships / wishes /
# notes are the legacy names, kept forever so old files and the existing
# save_memory tool keep working; migration mirrors relationships -> people
# and the identity basics -> facts (copies, never moves/deletes, so nothing
# Mexo already stored can be lost by an upgrade). Local file only — memory
# never leaves this laptop.
MEMORY_VERSION = 2
CATEGORIES = (
    "identity", "facts", "preferences", "projects", "people",
    "relationships", "mistakes", "corrections", "wishes", "notes",
)
# Interim forget channel: main.py's save_memory tool has no delete verb yet,
# so the prompt sends value="__FORGET__" to delete a key. The integrator can
# replace this with a proper forget_memory tool calling forget_by_query().
FORGET_SENTINEL = "__FORGET__"

_SECRET_KEY_HINTS = ("password", "passwd", "otp", "pin_code", "cvv",
                     "api_key", "apikey", "secret", "token", "private_key")
_SECRET_VALUE_RE = re.compile(
    r"(AIza[0-9A-Za-z_\-]{20,}|sk-[0-9A-Za-z_\-]{20,}|"
    r"ghp_[0-9A-Za-z]{20,}|xox[baprs]-[0-9A-Za-z\-]{10,})")


def _looks_secret(key: str, value: str) -> bool:
    """Passwords/OTP/API keys are NEVER stored in memory, whoever asks."""
    k = str(key or "").lower()
    if any(h in k for h in _SECRET_KEY_HINTS):
        return True
    return bool(_SECRET_VALUE_RE.search(str(value or "")))


def _empty_memory() -> dict:
    mem = {cat: {} for cat in CATEGORIES}
    mem["sessions"] = []
    mem["_meta"] = {"version": MEMORY_VERSION}
    return mem


def _migrate(data: dict) -> tuple[dict, bool]:
    """Bring any older long_term.json to v2 in place. Returns (data, changed).
    Pure dict work — unit-testable without touching disk. Preserves every
    existing entry exactly; only ADDS categories and mirror copies."""
    changed = False
    for cat in CATEGORIES:
        if not isinstance(data.get(cat), dict):
            if cat in data and data[cat]:
                continue            # unexpected shape: leave it, don't wipe
            data[cat] = {}
            changed = True
    if not isinstance(data.get("sessions"), list):
        data["sessions"] = []
        changed = True
    # relationships (legacy) -> people (structured name)
    for key, entry in list((data.get("relationships") or {}).items()):
        if key not in data["people"]:
            data["people"][key] = entry
            changed = True
    # identity basics -> facts, so retrieve("website") etc. hits structured data
    for key in ("name", "city", "website", "language", "creator_name",
                "creator_location"):
        entry = (data.get("identity") or {}).get(key)
        if entry and key not in data["facts"]:
            data["facts"][key] = entry
            changed = True
    meta = data.get("_meta")
    if not isinstance(meta, dict) or meta.get("version") != MEMORY_VERSION:
        data["_meta"] = {"version": MEMORY_VERSION,
                         "migrated": datetime.now().strftime("%Y-%m-%d")}
        changed = True
    return data, changed


def load_memory() -> dict:
    if not MEMORY_PATH.exists():
        return _empty_memory()
    with _lock:
        try:
            data = json.loads(MEMORY_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data, changed = _migrate(data)
                if changed:
                    # Persist the migration once, atomically, so the file on
                    # disk shows the v2 structure. Failure to write must not
                    # lose the in-memory copy.
                    try:
                        tmp = MEMORY_PATH.with_suffix(".tmp")
                        tmp.write_text(json.dumps(data, indent=2,
                                                  ensure_ascii=False),
                                       encoding="utf-8")
                        tmp.replace(MEMORY_PATH)
                    except Exception as e:
                        print(f"[Memory] ⚠️ Migration save error: {e}")
                return data
            return _empty_memory()
        except Exception as e:
            print(f"[Memory] ⚠️ Load error: {e}")
            return _empty_memory()

def _all_entries(memory: dict) -> list[tuple]:
    entries = []
    for cat, items in memory.items():
        if cat.startswith("_") or not isinstance(items, dict):
            continue
        for key, entry in items.items():
            if isinstance(entry, dict) and "value" in entry:
                entries.append((cat, key, entry))
    return entries


# Set by main.py so a trim can reach the activity log. Deleting something a
# person told you and mentioning it only on stdout is how a memory loses trust.
_trim_notifier = None


def set_trim_notifier(fn) -> None:
    """Register a callable(str) that surfaces trims to the user."""
    global _trim_notifier
    _trim_notifier = fn


def _trim_to_limit(memory: dict) -> dict:
    if len(json.dumps(memory, ensure_ascii=False)) <= MEMORY_MAX_CHARS:
        return memory
    entries = _all_entries(memory)
    entries.sort(key=lambda t: t[2].get("updated", "0000-00-00"))
    dropped = []
    for cat, key, _ in entries:
        if len(json.dumps(memory, ensure_ascii=False)) <= MEMORY_MAX_CHARS:
            break
        del memory[cat][key]
        dropped.append(f"{cat}/{key}")
        print(f"[Memory] 🗑️  Trimmed {cat}/{key}")
    if dropped and _trim_notifier:
        try:
            _trim_notifier(
                f"SYS: Memory full — forgot {len(dropped)} oldest entries "
                f"({', '.join(dropped[:3])}{'…' if len(dropped) > 3 else ''})"
            )
        except Exception:
            pass
    return memory

def save_memory(memory: dict) -> None:
    if not isinstance(memory, dict):
        return
    memory = _trim_to_limit(memory)
    MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        tmp = MEMORY_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(memory, indent=2, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(MEMORY_PATH)


def _truncate_value(val: str) -> str:
    if isinstance(val, str) and len(val) > MAX_VALUE_LENGTH:
        return val[:MAX_VALUE_LENGTH].rstrip() + "…"
    return val


def _recursive_update(target: dict, updates: dict) -> bool:
    changed = False
    for key, value in updates.items():
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, dict) and "value" not in value:
            if key not in target or not isinstance(target[key], dict):
                target[key] = {}
                changed = True
            if _recursive_update(target[key], value):
                changed = True
        else:
            raw_val = str(value["value"] if isinstance(value, dict) else value)
            if raw_val.strip() == FORGET_SENTINEL:
                if key in target:
                    del target[key]
                    changed = True
                continue
            if _looks_secret(key, raw_val):
                print(f"[Memory] 🔒 Secret jaisi cheez store nahi ki: {key}")
                continue
            new_val  = _truncate_value(raw_val)
            entry    = {"value": new_val, "updated": datetime.now().strftime("%Y-%m-%d")}
            existing = target.get(key, {})
            if not isinstance(existing, dict) or existing.get("value") != new_val:
                target[key] = entry
                changed = True
    return changed


def update_memory(memory_update: dict) -> dict:
    if not isinstance(memory_update, dict) or not memory_update:
        return load_memory()
    memory = load_memory()
    if _recursive_update(memory, memory_update):
        save_memory(memory)
        print(f"[Memory] 💾 Saved: {list(memory_update.keys())}")
    return memory

def _entry_value(entry) -> str:
    """Accept both the {'value': ..., 'updated': ...} shape and a bare string,
    because early versions of the store wrote plain strings."""
    if isinstance(entry, dict):
        return str(entry.get("value", "") or "").strip()
    return str(entry or "").strip()


def _pretty(key: str) -> str:
    return key.replace("_", " ").strip()


# Identity is always in the prompt; these categories compete for the remaining
# budget by recency.
_CATEGORY_LABELS = {
    "facts":         "Facts",
    "preferences":   "Preferences",
    "projects":      "Active projects / goals",
    "people":        "People in their life",
    "relationships": "People in their life",
    "corrections":   "Corrections Mexo taught you (follow these, do not repeat the old mistake)",
    "mistakes":      "Past mistakes to avoid repeating",
    "wishes":        "Wishes / plans",
    "notes":         "Notes",
}

_IDENTITY_FIELDS = ["name", "age", "birthday", "city", "job",
                    "language", "school", "nationality"]


def format_memory_for_prompt(memory: dict | None) -> str:
    """Build the memory block that goes into the system prompt.

    This used to dump everything. It now sends three things:

      1. IDENTITY  - always, in full. It is small, and it is wrong for the
         assistant to have to look up your name.
      2. RECENT    - the most recently updated entries from every other
         category, up to PROMPT_CORE_CHARS. Recency is the cheapest useful
         relevance signal available without embeddings.
      3. AN INDEX  - the *keys* of everything else, values omitted.

    Point 3 is what makes recall work at all. A model cannot decide to look
    something up if it does not know the thing exists: with only points 1 and 2,
    "who is Ayse?" would get "I don't know" while ayse_sister sat on disk
    unread. The index costs a few hundred characters and turns recall from a
    gamble into a lookup.

    Net effect on latency: this block is SMALLER than the old full dump, so
    every session connects with fewer tokens. Occasionally the model spends one
    extra round trip on recall_memory - covered by the acknowledgment it
    already speaks before any slow step."""
    if not memory:
        return ""

    core_lines: list[str] = []

    # 1. Identity - always, in full
    identity = memory.get("identity", {}) or {}
    for field in _IDENTITY_FIELDS:
        val = _entry_value(identity.get(field))
        if not val:
            continue
        if field == "language":
            # Labelled as an observation, not a setting. A bare "Language:
            # English" line written months ago reads like a standing order and
            # was one of the reasons a Turkish question came back in English.
            core_lines.append(
                f"Has spoken to you in: {val} (an observation about the past — "
                f"always answer in the language of their CURRENT message)")
        else:
            core_lines.append(f"{field.title()}: {val}")
    for key, entry in identity.items():
        if key in _IDENTITY_FIELDS:
            continue
        val = _entry_value(entry)
        if val:
            core_lines.append(f"{_pretty(key).title()}: {val}")

    # 2. Everything else, most recently updated first
    rest: list[tuple[str, str, str, str]] = []   # (updated, cat, key, value)
    # Identity already shown in full above; its facts/ mirror copies and
    # people/relationships mirrors must not eat the prompt budget twice.
    _seen_kv: set[tuple[str, str]] = {
        (k, _entry_value(v)) for k, v in identity.items() if _entry_value(v)}
    for cat in _CATEGORY_LABELS:
        for key, entry in (memory.get(cat, {}) or {}).items():
            val = _entry_value(entry)
            if not val or (key, val) in _seen_kv:
                continue
            _seen_kv.add((key, val))
            updated = (entry.get("updated", "") if isinstance(entry, dict) else "") or "0000-00-00"
            rest.append((updated, cat, key, val))
    rest.sort(key=lambda t: t[0], reverse=True)

    used    = sum(len(l) + 1 for l in core_lines)
    shown: dict[str, list[str]] = {}
    overflow: dict[str, list[str]] = {}

    # Recency decides order, but no single category may take the whole budget.
    # Without the cap, someone with forty stored preferences gets a prompt that
    # is forty preferences and not one person's name — the categories that
    # matter most in conversation are also the ones that change least often, so
    # pure recency systematically buries them.
    per_cat_used: dict[str, int] = {}
    for _updated, cat, key, val in rest:
        line = f"  - {_pretty(key).title()}: {val}"
        if (per_cat_used.get(cat, 0) < PROMPT_MAX_PER_CATEGORY
                and used + len(line) + 1 <= PROMPT_CORE_CHARS):
            shown.setdefault(cat, []).append(line)
            per_cat_used[cat] = per_cat_used.get(cat, 0) + 1
            used += len(line) + 1
        else:
            overflow.setdefault(cat, []).append(_pretty(key))

    # The index is a table of contents, so it is interleaved across categories
    # rather than continuing in recency order. Sorted by recency it would list
    # twenty-four preferences before the first relationship, and the one entry
    # the index exists for — the old fact the model has no other way to know
    # about — would fall off the end.
    indexed: list[str] = []
    if overflow:
        cats  = [c for c in _CATEGORY_LABELS if overflow.get(c)]
        cursor = {c: 0 for c in cats}
        while cats:
            for cat in list(cats):
                i = cursor[cat]
                if i >= len(overflow[cat]):
                    cats.remove(cat)
                    continue
                indexed.append(overflow[cat][i])
                cursor[cat] = i + 1

    for cat, label in _CATEGORY_LABELS.items():
        if shown.get(cat):
            core_lines.append("")
            core_lines.append(f"{label}:")
            core_lines.extend(shown[cat])

    if not core_lines and not indexed:
        return ""

    out = [
        "[WHAT YOU KNOW ABOUT THIS PERSON — use naturally, never recite like a list]",
        *core_lines,
    ]

    # 3. The index of what is on disk but not in this prompt
    if indexed:
        budget, names = PROMPT_INDEX_CHARS, []
        for n in indexed:
            if budget - len(n) - 2 < 0:
                break
            names.append(n)
            budget -= len(n) + 2
        if names:
            out.append("")
            out.append(
                "[ALSO REMEMBERED — values not shown here. Call recall_memory "
                "with a keyword to read any of these before saying you do not know]"
            )
            out.append(", ".join(names)
                       + (f" (+{len(indexed) - len(names)} more)"
                          if len(indexed) > len(names) else ""))

    return "\n".join(out) + "\n"


# ── Recall ────────────────────────────────────────────────────────────────────

def _score(query_words: list[str], cat: str, key: str, value: str) -> int:
    """Cheap lexical relevance. No embeddings, no network, no model call - this
    runs in well under a millisecond, which is the entire point: recall must
    cost one model round trip, never two."""
    hay_key = _pretty(key).lower()
    hay_val = value.lower()
    score   = 0
    for w in query_words:
        if not w:
            continue
        if w == hay_key:
            score += 10
        elif w in hay_key:
            score += 6
        if w in hay_val:
            score += 3
        if w in cat:
            score += 1
    return score


def search_memory(query: str, limit: int = 8) -> str:
    """Find stored facts matching `query`. Backs the recall_memory tool.

    An empty query is treated as "show me everything you know", capped - the
    model asks that when the user says "what do you remember about me?"."""
    memory = load_memory()
    words  = [w for w in re.split(r"[^\w]+", (query or "").lower()) if len(w) > 1]

    rows: list[tuple[int, str, str, str]] = []
    _seen: set[tuple[str, str]] = set()
    for cat, items in memory.items():
        if cat.startswith("_") or not isinstance(items, dict):
            continue                     # skip 'sessions'/'_meta'
        for key, entry in items.items():
            val = _entry_value(entry)
            if not val or (key, val) in _seen:
                continue
            _seen.add((key, val))
            s = _score(words, cat, key, val) if words else 1
            if s > 0:
                rows.append((s, cat, key, val))

    if not rows:
        return (f"Nothing stored about '{query}'." if query
                else "I have not stored anything about this person yet.")

    rows.sort(key=lambda r: (-r[0], r[2]))
    lines = [f"{cat}/{_pretty(key)}: {val}" for _s, cat, key, val in rows[:max(1, limit)]]
    head  = (f"Stored facts matching '{query}':" if query
             else "Everything currently stored:")
    more  = (f"\n(+{len(rows) - len(lines)} more — search with a narrower keyword)"
             if len(rows) > len(lines) else "")
    return head + "\n" + "\n".join(lines) + more


def all_entries_for_ui() -> list[dict]:
    """Flat list for the memory panel: what JARVIS knows, and when it learned it.
    Sorted newest first so the panel opens on what changed most recently."""
    memory = load_memory()
    rows = []
    for cat, items in memory.items():
        if cat.startswith("_") or not isinstance(items, dict):
            continue
        for key, entry in items.items():
            val = _entry_value(entry)
            if not val:
                continue
            rows.append({
                "category": cat,
                "key":      key,
                "value":    val,
                "updated":  (entry.get("updated", "") if isinstance(entry, dict) else ""),
            })
    rows.sort(key=lambda r: (r["updated"] or "0000-00-00"), reverse=True)
    return rows

def remember(key: str, value: str, category: str = "notes") -> str:
    if category not in CATEGORIES:
        category = "notes"
    if _looks_secret(key, value):
        return "Ye password/OTP/API key jaisi cheez hai — memory me store nahi karunga."
    update_memory({category: {key: {"value": value}}})
    return f"Remembered: {category}/{key} = {value}"


def forget(key: str, category: str = "notes") -> str:
    memory = load_memory()
    cats = [category] if category in CATEGORIES else list(CATEGORIES)
    removed = []
    for cat_name in cats:
        cat = memory.get(cat_name, {})
        if isinstance(cat, dict) and key in cat:
            del cat[key]
            removed.append(f"{cat_name}/{key}")
    # Mirrored copies (people<->relationships, facts<->identity) go too,
    # warna 'bhool jao' ke baad bhi dusri copy se yaad aa jayega.
    for cat_name in CATEGORIES:
        cat = memory.get(cat_name, {})
        if isinstance(cat, dict) and key in cat:
            del cat[key]
            if f"{cat_name}/{key}" not in removed:
                removed.append(f"{cat_name}/{key}")
    if removed:
        save_memory(memory)
        return "Bhool gaya: " + ", ".join(removed)
    return f"Not found: {key}"


forget_memory = forget


# ── Session memory ─────────────────────────────────────────────────────────────

_SESSION_MAX = 3   # safety cap — in practice 0-1 entries after pop


def save_session_summary(summary: str, language: str = "") -> None:
    """Append a 1-2 sentence session summary to long_term.json['sessions']."""
    summary = (summary or "").strip()
    if not summary:
        return
    memory   = load_memory()
    sessions = memory.get("sessions", [])
    if not isinstance(sessions, list):
        sessions = []
    entry: dict = {
        "date":    datetime.now().strftime("%Y-%m-%d"),
        "summary": summary[:280],
    }
    if language:
        entry["language"] = language
    sessions.append(entry)
    memory["sessions"] = sessions[-_SESSION_MAX:]
    with _lock:
        MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        MEMORY_PATH.write_text(
            json.dumps(memory, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    print(f"[Memory] 📝 Session saved ({entry['date']}): {summary[:60]}…")


def pop_last_session() -> dict | None:
    """
    Return AND remove the most recent session entry.
    Calling this consumes the entry so it is never repeated in future briefings.
    """
    with _lock:
        if not MEMORY_PATH.exists():
            return None
        try:
            memory   = json.loads(MEMORY_PATH.read_text(encoding="utf-8"))
            sessions = memory.get("sessions", [])
            if not isinstance(sessions, list) or not sessions:
                return None
            entry = sessions.pop()          # remove the last entry
            memory["sessions"] = sessions
            MEMORY_PATH.write_text(
                json.dumps(memory, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            return entry
        except Exception as e:
            print(f"[Memory] ⚠️ pop_last_session error: {e}")
            return None

# ── Fast retrieval (feature 8) ───────────────────────────────────────────────
# retrieve(query) -> short text block for prompt context. Lexical only, no
# network/embeddings: a dict scan, well under a millisecond for any realistic
# store. Hindi/Hinglish stopwords are dropped so "meri website kya hai"
# searches for "website", not "meri/kya/hai".

_STOPWORDS = {
    "kya", "hai", "hain", "mera", "meri", "mere", "mujhe", "ka", "ki", "ke",
    "ko", "se", "me", "mein", "par", "aur", "bhi", "ye", "yeh", "wo", "woh",
    "the", "a", "an", "is", "are", "my", "me", "what", "who", "about",
    "baare", "bare", "yaad", "batao", "bata", "karo", "kar", "do", "da",
    "bhai", "sir", "jarvis", "please", "zara", "thoda",
}
# Query hints that should pull a whole category up the ranking.
_CATEGORY_HINTS = {
    "corrections": ("galat", "galti", "correction", "sudhar", "theek"),
    "mistakes": ("galti", "mistake", "fail", "nahi hua", "problem"),
    "people": ("kaun", "dost", "friend", "bhai", "behen", "family", "log"),
    "projects": ("project", "kaam", "work", "bana", "portfolio", "psd"),
    "preferences": ("pasand", "like", "favorite", "favourite", "chahiye"),
}


def _query_words(query: str) -> list[str]:
    words = [w for w in re.split(r"[^\w]+", (query or "").lower())
             if len(w) > 1 and w not in _STOPWORDS]
    return words


def retrieve_items(query: str = "", limit: int = 8,
                   memory: dict | None = None) -> list[dict]:
    """Ranked relevant entries: [{category, key, value, updated, score}].
    Empty query = identity + most recent entries (the 'kya yaad hai' case)."""
    memory = memory if memory is not None else load_memory()
    words = _query_words(query)
    qlow = (query or "").lower()
    hinted = {cat for cat, hints in _CATEGORY_HINTS.items()
              if any(h in qlow for h in hints)}
    rows: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for cat in CATEGORIES:
        items = memory.get(cat, {})
        if not isinstance(items, dict):
            continue
        for key, entry in items.items():
            val = _entry_value(entry)
            if not val or (key, val) in seen:
                continue
            seen.add((key, val))
            updated = (entry.get("updated", "")
                       if isinstance(entry, dict) else "") or ""
            if words:
                score = _score(words, cat, key, val)
                # Prefix match ("websit" -> "website") for half-heard words.
                hay = (_pretty(key) + " " + val).lower()
                for w in words:
                    if len(w) >= 4 and any(tok.startswith(w[:5])
                                           for tok in re.split(r"[^\w]+", hay)):
                        score += 2
                if cat in hinted:
                    score += 4
                if score <= 0:
                    continue
            else:
                score = 10 if cat == "identity" else 1
            rows.append({"category": cat, "key": key, "value": val,
                         "updated": updated, "score": score})
    rows.sort(key=lambda r: (-r["score"], r["updated"] or "0000-00-00",
                             r["key"]), reverse=False)
    # Stable two-pass: recency desc within equal score.
    rows.sort(key=lambda r: r["updated"] or "0000-00-00", reverse=True)
    rows.sort(key=lambda r: -r["score"])
    return rows[:max(1, limit)]


def retrieve(query: str = "", limit: int = 8, max_chars: int = 1200,
             memory: dict | None = None) -> str:
    """Relevant memory as a compact prompt-ready text block ('' if nothing)."""
    items = retrieve_items(query, limit=limit, memory=memory)
    if not items:
        return ""
    lines, used = [], 0
    for it in items:
        line = f"- [{it['category']}] {_pretty(it['key'])}: {it['value']}"
        if used + len(line) + 1 > max_chars:
            break
        lines.append(line)
        used += len(line) + 1
    if not lines:
        return ""
    head = ("[RELEVANT MEMORY — local file se, use naturally]"
            if query else "[WHAT YOU REMEMBER — local file se]")
    return head + "\n" + "\n".join(lines) + "\n"


# ── Voice memory commands (feature 8) ────────────────────────────────────────
# handle_memory_command(text) -> reply str, or None if the utterance is not a
# memory command. Integrator: call this on the transcript before the model,
# or expose forget_by_query() as a tool. Prompt routing via save_memory /
# recall_memory also works today (see FORGET_SENTINEL).

def _slug(text: str, max_len: int = 40) -> str:
    s = re.sub(r"[^\w]+", "_", (text or "").strip().lower()).strip("_")
    return (s[:max_len].rstrip("_") or "note")


def forget_by_query(query: str) -> str:
    """'ye bhool jao X' — delete only on an unambiguous match. Several
    matches: list them and ask, never bulk-delete on a guess."""
    q = (query or "").strip()
    if not q:
        return "Kya bhool jau, sir? Cheez ka naam batao."
    if q.lower() in ("sab", "sab kuch", "everything", "all"):
        return ("Sab kuch bhoolne ko keh rahe ho — ye wapas nahi aayega. "
                "Pakka hai to bolo: 'sab kuch bhool jao pakka'.")
    items = retrieve_items(q, limit=6)
    # Only strong matches may be deleted.
    strong = [it for it in items if it["score"] >= 6]
    if not strong:
        return f"'{q}' se milti koi yaad mili hi nahi, kuch delete nahi kiya."
    if len(strong) > 1 and strong[0]["score"] == strong[1]["score"]:
        listing = "; ".join(f"{it['category']}/{_pretty(it['key'])}: {it['value']}"
                            for it in strong[:4])
        return (f"Ek se zyada yaad milti hai: {listing}. Kaunsi bhool jau, "
                f"saaf naam batao — guess karke delete nahi karunga.")
    top = strong[0]
    return forget(top["key"], top["category"])


def forget_everything() -> str:
    """Only after the explicit 'pakka' confirmation in handle_memory_command."""
    mem = _empty_memory()
    save_memory(mem)
    return "Sab yaad mita di, sir. Nayi shuruaat."


def handle_memory_command(text: str) -> str | None:
    t = (text or "").strip()
    low = t.lower()
    if not t:
        return None
    if re.search(r"\bsab kuch bhool jao pakka\b", low):
        return forget_everything()
    m = re.search(r"(?:ye|yeh|is(?:ko)?)?\s*bhool jao\s*(.*)$", low)
    if m or "bhool ja" in low:
        rest = (m.group(1) if m else "").strip(" .")
        # "X bhool jao" — subject before the verb.
        if not rest:
            rest = re.sub(r".*?(?:ye|yeh)?\s*bhool ja\w*\s*", "", low).strip()
        if not rest:
            before = re.split(r"\bbhool ja\w*\b", low)[0].strip(" ,")
            before = re.sub(r"^(ye|yeh|isko|is)\s+", "", before)
            rest = before
        return forget_by_query(rest)
    m = re.search(r"(?:yaad rakho|yaad rakhna|remember(?: that)?)\s*[:,]?\s*(.+)$",
                  low)
    if m:
        fact = m.group(1).strip(" .")
        if _looks_secret("note", fact):
            return ("Ye password/OTP/API key jaisi cheez hai — memory me "
                    "store nahi karunga, sir.")
        key = _slug(" ".join(fact.split()[:5]))
        remember(key, fact, "facts")
        return f"Yaad rakh liya, sir: {fact}"
    if re.search(r"kya yaad hai|kya kya yaad|what do you remember", low):
        rest = re.sub(r".*kya(?: kya)? yaad hai\s*", "", low).strip(" ?")
        block = retrieve(rest, limit=12, max_chars=1600)
        if not block:
            return "Abhi kuch khaas yaad nahi hai, sir. 'Yaad rakho...' bolkar sikhao."
        return block
    return None


# ── Self-learning, bounded (feature 9) ───────────────────────────────────────
# JARVIS learns ONLY by writing to local memory / improvement notes. It never
# edits its own code and never installs anything silently: propose_change()
# records a proposal and returns a confirm-gate instruction; a human (Mexo,
# or Muse on his say-so) applies it.

DATA_DIR = BASE_DIR / "data"
IMPROVEMENTS_PATH = DATA_DIR / "improvements.md"
IMPROVEMENTS_TXT_PATH = DATA_DIR / "improvements.txt"
FAILURES_PATH = DATA_DIR / "failures.jsonl"


def record_correction(wrong: str, right: str, context: str = "") -> str:
    """Auto-remember a correction so the same mistake is not repeated."""
    wrong, right = (wrong or "").strip(), (right or "").strip()
    if not right:
        return ""
    key = _slug(context or wrong or right)
    value = (f"Galat: {wrong} -> Sahi: {right}" if wrong else f"Sahi: {right}")
    if context:
        value += f" ({context})"
    update_memory({
        "corrections": {key: {"value": value}},
        "mistakes": {key: {"value": f"Ye galti dobara mat karo: {value}"}},
    })
    return f"Correction yaad rakh li: {value}"


def record_teaching(topic: str, lesson: str) -> str:
    """'Seekho: ...' / taught fact -> structured memory."""
    topic, lesson = (topic or "").strip(), (lesson or "").strip()
    if not lesson:
        return ""
    if _looks_secret(topic, lesson):
        return "Ye secret jaisi cheez hai — store nahi karunga."
    remember(_slug(topic or lesson), lesson, "facts")
    return f"Seekh liya: {lesson}"


_CORRECTION_PATTERNS = (
    # "nahi, X nahi Y hai" / "X nahi, Y hai"
    re.compile(r"(?:nahi|nahin|no)[, ]+(.+?)\s+nahi(?:n)?[, ]+(.+?)\s+hai\b", re.I),
    re.compile(r"galat(?: hai)?[, :]+(.+?)\s+nahi(?:n)?[, ]+(.+?)(?:\s+hai)?\s*$", re.I),
    # "correction: ..." / "sahi ye hai: ..."
    re.compile(r"(?:correction|sahi ye hai|sahi baat ye hai)\s*[:,]\s*(.+)$", re.I),
)


def learn_from_correction(text: str) -> str | None:
    """Detect an explicit correction in an utterance and store it.
    Conservative on purpose: only clear correction phrasing, never a guess.
    Returns the stored note, or None if it was not a correction."""
    t = (text or "").strip()
    for i, pat in enumerate(_CORRECTION_PATTERNS):
        m = pat.search(t)
        if not m:
            continue
        if i < 2:
            return record_correction(m.group(1).strip(" ,"),
                                     m.group(2).strip(" ,"))
        return record_correction("", m.group(1).strip(" ."))
    return None


def log_failure(what: str, error: str = "", suggestion: str = "",
                failures_path: Path | None = None,
                improvements_path: Path | None = None) -> str:
    """Append a failure to data/failures.jsonl + a readable entry in
    data/improvements.md (the list Mexo can send to Muse)."""
    what = (what or "").strip()
    if not what:
        return ""
    entry = {"date": datetime.now().isoformat(timespec="seconds"),
             "what": what[:300], "error": str(error or "")[:300],
             "suggestion": str(suggestion or "")[:300]}
    fp = failures_path or FAILURES_PATH
    try:
        fp.parent.mkdir(parents=True, exist_ok=True)
        with fp.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[Memory] failure log nahi likh paya: {e}")
    add_improvement(f"Failure: {what}",
                    (f"Error: {error}. " if error else "")
                    + (suggestion or "Wajah dekho aur fix karo."),
                    source="failure-log", path=improvements_path)
    return f"Failure note kar liya: {what}"


def add_improvement(title: str, detail: str = "", source: str = "jarvis",
                    path: Path | None = None) -> str:
    """One checkbox line in data/improvements.md. Dedupes by title."""
    title = (title or "").strip()
    if not title:
        return ""
    p = path or IMPROVEMENTS_PATH
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        existing = p.read_text(encoding="utf-8") if p.exists() else (
            "# JARVIS improvement list\n\n"
            "Ye list Mexo Muse ko bhej sakta hai. JARVIS khud apna code "
            "nahi badalta — pehle Mexo approve karega, phir change hoga.\n\n")
        if title.lower() in existing.lower():
            return f"Ye improvement pehle se list me hai: {title}"
        line = (f"- [ ] **{title}**"
                + (f" — {detail.strip()}" if detail.strip() else "")
                + f"  _(source: {source}, {datetime.now():%Y-%m-%d})_\n")
        p.write_text(existing + line, encoding="utf-8")
        # v8.9: wahi kami improvements.txt me bhi (Mexo ki txt file).
        try:
            from core import v89 as _v89
            _v89.add_kami(title + (f" — {detail.strip()}" if detail.strip() else ""))
        except Exception:
            pass
        return f"Improvement list me jod diya: {title}"
    except Exception as e:
        print(f"[Memory] improvements.md nahi likh paya: {e}")
        return ""


def list_improvements(path: Path | None = None) -> str:
    p = path or IMPROVEMENTS_PATH
    try:
        if p.exists():
            text = p.read_text(encoding="utf-8").strip()
            if text:
                return text
    except Exception:
        pass
    return "Improvement list khaali hai, sir."


def propose_change(title: str, detail: str = "") -> str:
    """Bounded self-improvement: record + ask. NEVER apply/install silently.
    Returns a [CONFIRMATION_PENDING]-style instruction for the model; the
    actual change happens only after Mexo approves (and a human/Muse
    applies it)."""
    add_improvement(f"Proposal: {title}", detail, source="jarvis-proposal")
    return (f"[NEEDS_APPROVAL] Maine ek sudhaar socha hai: {title}. "
            f"{detail} Ye maine improvement list (data/improvements.md) me "
            f"likh diya hai. Main khud code nahi badlunga aur kuch install "
            f"nahi karunga — Mexo sir approve karein to Muse se karwa "
            f"lena. User ko ye saaf batao aur unka jawab suno.")
