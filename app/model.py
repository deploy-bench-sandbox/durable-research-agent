import re
import time
from collections import Counter

from app.config import MODEL_DELAY_SECONDS

WORD = re.compile(r"[a-z]+")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
COMMON_WORDS = {
    "about", "after", "because", "before", "being", "between", "could", "other", "their",
    "there", "these", "those", "under", "where", "which", "while", "would",
}


def key_terms(text, limit):
    counts = Counter(word for word in WORD.findall(text.lower()) if len(word) > 4 and word not in COMMON_WORDS)
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [word for word, _ in ranked[:limit]]


def summarize(title, text):
    time.sleep(MODEL_DELAY_SECONDS)
    return {
        "title": title,
        "summary": SENTENCE_END.split(text.strip())[0],
        "key_terms": key_terms(text, 3),
        "words": len(text.split()),
    }


def combine(summaries):
    time.sleep(MODEL_DELAY_SECONDS)
    themes = key_terms(" ".join(f"{item['title']} {item['summary']}" for item in summaries), 5)
    return {
        "report": f"{len(summaries)} documents reviewed. Recurring themes: {', '.join(themes)}.",
        "themes": themes,
        "findings": [{"title": item["title"], "summary": item["summary"]} for item in summaries],
        "words_read": sum(item["words"] for item in summaries),
    }
