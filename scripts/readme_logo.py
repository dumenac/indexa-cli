"""Draw the README logo: "indexa-cli" as ANSI Shadow ASCII art, in Indexa blue.

    uv run python scripts/readme_logo.py

Writes docs/images/logo-light.svg and docs/images/logo-dark.svg. The art is drawn as
shapes rather than text: GitHub images can't load fonts, and in most system monospace
fonts the box-drawing characters leave gaps between lines.
"""

from __future__ import annotations

from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "images"

# ANSI Shadow figlet glyphs, six rows each.
GLYPHS = {
    "i": ["██╗", "██║", "██║", "██║", "██║", "╚═╝"],
    "n": [
        "███╗   ██╗",
        "████╗  ██║",
        "██╔██╗ ██║",
        "██║╚██╗██║",
        "██║ ╚████║",
        "╚═╝  ╚═══╝",
    ],
    "d": ["██████╗ ", "██╔══██╗", "██║  ██║", "██║  ██║", "██████╔╝", "╚═════╝ "],
    "e": ["███████╗", "██╔════╝", "█████╗  ", "██╔══╝  ", "███████╗", "╚══════╝"],
    "x": ["██╗  ██╗", "╚██╗██╔╝", " ╚███╔╝ ", " ██╔██╗ ", "██╔╝ ██╗", "╚═╝  ╚═╝"],
    "a": [" █████╗ ", "██╔══██╗", "███████║", "██╔══██║", "██║  ██║", "╚═╝  ╚═╝"],
    "-": ["      ", "      ", "█████╗", "╚════╝", "      ", "      "],
    "c": [" ██████╗", "██╔════╝", "██║     ", "██║     ", "╚██████╗", " ╚═════╝"],
    "l": ["██╗     ", "██║     ", "██║     ", "██║     ", "███████╗", "╚══════╝"],
}

# #236FC7 is Indexa Capital's brand blue (their site's theme-color); #002A56 is the
# navy their header gradient fades into. The dark variant lifts both so they read on
# GitHub's dark background.
THEMES = {
    "light": {"block": "#236FC7", "shadow": "#002A56"},
    "dark": {"block": "#3A86DA", "shadow": "#5B7FA8"},
}

CELL_W, CELL_H = 12, 24  # a terminal cell, roughly 1:2
GAP = 3  # half the distance between the two strokes of a double line
STROKE = 1.75
PAD = 4

# Double-line box characters as path segments in cell-local coordinates.
_L, _R, _T, _B = 0, CELL_W, 0, CELL_H
_CX, _CY = CELL_W / 2, CELL_H / 2
_BOX = {
    "═": [f"M{_L},{_CY - GAP}H{_R}", f"M{_L},{_CY + GAP}H{_R}"],
    "║": [f"M{_CX - GAP},{_T}V{_B}", f"M{_CX + GAP},{_T}V{_B}"],
    "╔": [f"M{_R},{_CY - GAP}H{_CX - GAP}V{_B}", f"M{_R},{_CY + GAP}H{_CX + GAP}V{_B}"],
    "╗": [f"M{_L},{_CY - GAP}H{_CX + GAP}V{_B}", f"M{_L},{_CY + GAP}H{_CX - GAP}V{_B}"],
    "╚": [f"M{_R},{_CY + GAP}H{_CX - GAP}V{_T}", f"M{_R},{_CY - GAP}H{_CX + GAP}V{_T}"],
    "╝": [f"M{_L},{_CY + GAP}H{_CX + GAP}V{_T}", f"M{_L},{_CY - GAP}H{_CX - GAP}V{_T}"],
}


def render_rows(word: str) -> list[str]:
    return ["".join(GLYPHS[ch][row] for ch in word) for row in range(6)]


def _shift(segment: str, dx: float, dy: float) -> str:
    """Move a segment made only of M x,y / H x / V y commands by (dx, dy)."""
    out = []
    for part in segment.replace("H", " H").replace("V", " V").split():
        cmd, rest = part[0], part[1:]
        if cmd == "M":
            x, y = (float(v) for v in rest.split(","))
            out.append(f"M{x + dx:g},{y + dy:g}")
        elif cmd == "H":
            out.append(f"H{float(rest) + dx:g}")
        else:
            out.append(f"V{float(rest) + dy:g}")
    return "".join(out)


def build_svg(rows: list[str], block: str, shadow: str) -> str:
    cols = max(len(r) for r in rows)
    blocks, lines = [], []
    for r, row in enumerate(rows):
        y = PAD + r * CELL_H
        c = 0
        while c < len(row):
            ch = row[c]
            if ch == "█":
                # One rectangle per run of blocks, so no seams show between cells.
                start = c
                while c < len(row) and row[c] == "█":
                    c += 1
                x, w = PAD + start * CELL_W, (c - start) * CELL_W
                blocks.append(f"M{x},{y}h{w}v{CELL_H}h{-w}z")
                continue
            if ch in _BOX:
                lines.extend(_shift(seg, PAD + c * CELL_W, y) for seg in _BOX[ch])
            elif ch != " ":
                raise ValueError(f"no shape for {ch!r}")
            c += 1
    width, height = cols * CELL_W + 2 * PAD, len(rows) * CELL_H + 2 * PAD
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="title">\n'
        '  <title id="title">indexa-cli</title>\n'
        f'  <path fill="none" stroke="{shadow}" stroke-width="{STROKE}" '
        f'stroke-linecap="butt" stroke-linejoin="miter" d="{"".join(lines)}"/>\n'
        f'  <path fill="{block}" d="{"".join(blocks)}"/>\n'
        "</svg>\n"
    )


def main() -> None:
    rows = render_rows("indexa-cli")
    for name, colors in THEMES.items():
        path = OUT_DIR / f"logo-{name}.svg"
        path.write_text(build_svg(rows, **colors), encoding="utf-8")
        print(f"wrote {path.relative_to(OUT_DIR.parent.parent)}")


if __name__ == "__main__":
    main()
