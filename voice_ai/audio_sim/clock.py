"""Virtual demo clock. Subtitle times are computed, not read from the wall clock."""

from __future__ import annotations


def speech_ms(text: str) -> int:
    """Deterministic spoken duration at fourteen characters per second."""

    count = len(" ".join(text.split()))
    if count == 0:
        return 400
    return max(400, (count * 1000) // 14)


def format_timestamp(total_ms: int, *, vtt: bool) -> str:
    """Format ``total_ms`` as ``HH:MM:SS,mmm`` or ``HH:MM:SS.mmm``."""

    if isinstance(total_ms, bool) or not isinstance(total_ms, int):
        raise TypeError("timestamp must be an int")
    if total_ms < 0:
        raise ValueError("timestamp must be >= 0")
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1_000)
    sep = "." if vtt else ","
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{sep}{millis:03d}"


def clock_label(total_ms: int) -> str:
    """Short clock for the storyboard, ``M:SS`` or ``M:SS.mmm``."""

    if total_ms < 0:
        raise ValueError("timestamp must be >= 0")
    minutes, rem = divmod(total_ms, 60_000)
    seconds, millis = divmod(rem, 1_000)
    if millis:
        return f"{minutes}:{seconds:02d}.{millis:03d}"
    return f"{minutes}:{seconds:02d}"


def fit_durations(texts: list[str], span: int) -> list[int]:
    """Fit one duration per text into ``span`` without reading the wall clock."""

    if not texts:
        return []
    if span <= 0:
        raise ValueError("span must be positive")
    natural = [speech_ms(text) for text in texts]
    total = sum(natural)
    if total <= span:
        return natural
    scaled = [max(200, value * span // total) for value in natural]
    scaled[-1] += span - sum(scaled)
    if scaled[-1] < 200 or any(item <= 0 for item in scaled):
        base, extra = divmod(span, len(texts))
        if base <= 0:
            return [1 for _ in texts]
        scaled = [base for _ in texts]
        for index in range(extra):
            scaled[index] += 1
    return scaled
