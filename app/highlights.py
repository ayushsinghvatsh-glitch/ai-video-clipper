from dataclasses import dataclass
from typing import Any

@dataclass
class Candidate:
    start: float
    end: float
    score: float
    text: str

def suggest_highlights(segments: list[dict[str, Any]], duration: float, clip_length: int = 45, max_clips: int = 8) -> list[Candidate]:
    """MVP speech-density heuristic; not a semantic virality detector."""
    if not segments or duration <= 0:
        return []
    candidates = []
    step = max(10, clip_length // 2)
    for start in range(0, max(1, int(duration - 3)), step):
        end = min(duration, start + clip_length)
        chosen = [s for s in segments if float(s.get("end", 0)) > start and float(s.get("start", 0)) < end]
        text = " ".join(str(s.get("text", "")).strip() for s in chosen).strip()
        words = len(text.split())
        if words < 8:
            continue
        density = words / max(1.0, end - start)
        score = min(1.0, density / 3.0) * 0.7 + min(1.0, words / 100.0) * 0.3
        candidates.append(Candidate(float(start), float(end), round(score, 3), text))
    selected = []
    for item in sorted(candidates, key=lambda c: c.score, reverse=True):
        if all(item.end <= other.start or item.start >= other.end for other in selected):
            selected.append(item)
        if len(selected) >= max_clips:
            break
    return sorted(selected, key=lambda c: c.start)
