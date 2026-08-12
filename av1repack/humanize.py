"""Formatting shared by the per-file rows, the overall line, and the summary."""
from __future__ import annotations

SIZE_UNITS = ("B", "KB", "MB", "GB", "TB")


def clock_text(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 3600}:{whole // 60 % 60:02d}:{whole % 60:02d}"


def size_text(count: float) -> str:
    """Decimal units, matching how drives and ffprobe report sizes."""
    for unit in SIZE_UNITS:
        if abs(count) < 1000.0 or unit == SIZE_UNITS[-1]:
            return f"{count:.0f} {unit}" if unit == "B" else f"{count:.2f} {unit}"
        count /= 1000.0


def size_pair(done: float, total: float) -> str:
    """Both figures under one unit, so the pair reads as a fraction.

    The unit comes from the total: scaling each side on its own would print
    two units and lose the comparison the line exists to make.
    """
    part, whole = float(done), float(total)
    for unit in SIZE_UNITS:
        if abs(whole) < 1000.0 or unit == SIZE_UNITS[-1]:
            break
        part /= 1000.0
        whole /= 1000.0
    if unit == SIZE_UNITS[0] or abs(whole) >= 10.0:
        return f"{part:.0f}/{whole:.0f} {unit}"
    return f"{part:.1f}/{whole:.1f} {unit}"
