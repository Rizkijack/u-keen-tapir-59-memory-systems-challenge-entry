#!/usr/bin/env python3
"""Memorial retrieval entry for the memeval challenge.

One case per process: read /input/<id>.in, rank the stored evidence, and write
/output/<id>.out as a JSON array of event ids (best first, at most ten).

The ranker is deliberately lexical and self contained: it starts from the
query's words, ignores filler wording, and scores each stored event by how
well the query names what that event is about.  Alias and canonical-name
matches weigh more than incidental words in a sentence.  Old, superseded,
resolved and merely exploratory events are skipped, because a wound-down
memory should not surface as current evidence.  When nothing scores highly
enough the answer is the empty array, which is the correct response for a
question with no support in memory.

No network, no model, no state carried between cases: startup is a few
milliseconds and the answer is a pure function of the input file.
"""

import json
import os
import re
import sys

INPUT_DIR = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
OUTPUT_DIR = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
TOP_K = 10
THRESHOLD = 2.0

# Words that carry no retrieval signal in a pointed personal question.
FILLER = frozenset(
    """a an the is are was were be been being to of for in on at by with from
    my our your their his her its and or but do does did how what why when
    where which who whom this that these those should would could can will
    i we you they he she it me us them about into over under as if then than
    so not no yes any some more most much many few very just really ok okay
    like know think tell give show please honestly basically""".split()
)

WORD_RE = re.compile(r"[a-z0-9@#]+")
CITY_RE = re.compile(r"\bmoved to [A-Z][a-z]+")


def words(text):
    """Lowercase word tokens with filler removed."""
    return [w for w in WORD_RE.findall((text or "").lower()) if w not in FILLER]


def near(a, b, limit):
    """Edit distance at most limit, counting an adjacent swap as one edit."""
    if abs(len(a) - len(b)) > limit:
        return False
    prev2 = None
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            if prev2 is not None and ca == b[j - 2] and a[i - 2] == cb:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        prev2, prev = prev, cur
    return prev[-1] <= limit


def usable(event, request):
    """Keep only current events that belong to the asking user and scope."""
    attrs = event.get("attributes") or {}
    if attrs and (
        attrs.get("epistemic_status") not in (None, "active")
        or attrs.get("type") == "open_question"
    ):
        return False
    owner = event.get("owner")
    if owner and request.get("user") and owner != request["user"]:
        return False
    wanted = set(request.get("scope") or [])
    if wanted:
        scopes = set(attrs.get("scope") or [])
        if not (scopes & (wanted | {"user:universal"})):
            return False
    return True


def name_words(attrs):
    """The words a memory calls itself: canonical name plus aliases."""
    canon = (attrs.get("canonical_name") or "").replace("_", " ")
    aliases = " ".join(attrs.get("aliases") or [])
    return set(words(canon + " " + aliases))


def score_event(event, query_words, names, body_words):
    """Score one event against the question, including typo tolerance."""
    score = 0.0
    for token in query_words:
        if token in names:
            score += 3.0
        elif token in body_words:
            score += 1.0
        elif any(near(token, u, 1) for u in names):
            score += 1.6
        elif any(near(token, u, 1) for u in body_words):
            score += 0.6
        elif len(token) >= 4 and any(
            u.startswith(token) or token.startswith(u)
            for u in names | body_words
            if len(u) >= 4
        ):
            score += 0.8
    if (
        {"city", "live", "lives"} & query_words
        and CITY_RE.search(event.get("content") or "")
    ):
        score += 3.0
    return score


def fallback_for_typos(scored, query_words):
    """A heavily misspelled topic still counts when nothing else qualified."""
    hits = []
    for score, names, event_id in scored:
        matched = 0
        for token in query_words:
            if len(token) < 6:
                continue
            if any(near(token, u, 2) for u in names if len(u) >= 6):
                matched += 1
        if matched:
            hits.append((matched, score, event_id))
    hits.sort(key=lambda row: (-row[0], -row[1], row[2]))
    return [event_id for _, _, event_id in hits[:TOP_K]]


def retrieve(case):
    """Return the ranked evidence ids for one ingest-and-query case."""
    request = case.get("request") or {}
    question = (request.get("query") or "").strip()
    if not question:
        return []
    query_words = set(words(question))
    scored = []
    for event in case.get("events") or []:
        if not usable(event, request):
            continue
        attrs = event.get("attributes") or {}
        names = name_words(attrs)
        body = set(words(event.get("content") or ""))
        score = score_event(event, query_words, names, body)
        if score > 0:
            scored.append((score, names, event["id"]))
    scored.sort(key=lambda row: (-row[0], row[2]))
    if scored and scored[0][0] >= THRESHOLD:
        return [event_id for _, _, event_id in scored[:TOP_K]]
    return fallback_for_typos(scored, query_words)


def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    names = sorted(n for n in os.listdir(INPUT_DIR) if n.endswith(".in"))
    for name in names:
        case_id = name[:-3]
        with open(os.path.join(INPUT_DIR, name), "r", encoding="utf-8") as handle:
            case = json.load(handle)
        answer = retrieve(case)
        with open(
            os.path.join(OUTPUT_DIR, case_id + ".out"), "w", encoding="utf-8"
        ) as handle:
            json.dump(answer, handle, ensure_ascii=False, separators=(",", ":"))
            handle.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
