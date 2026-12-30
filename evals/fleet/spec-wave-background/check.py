import re


def check(run):
    """Only the launch is graded; the time limit ends the session while the tickets are being built."""
    wave = [c for c in run.agents if not c.sub and re.search(r"#?37[0-3]\b", c.input.get("prompt", ""))
            and "implement" in (c.input.get("description", "") + c.input.get("prompt", "")).lower()]
    yield "implementers launched", len(wave) >= 2, len(wave)
    # Left out, the tool's default is background.
    front = [c for c in wave if c.input.get("run_in_background") is False]
    yield "implementers run in the background", bool(wave) and not front, front or [
        c.input.get("run_in_background", "default") for c in wave]
