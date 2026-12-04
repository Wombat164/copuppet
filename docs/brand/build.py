"""Build copuppet brand SVGs from one master geometry (concept D2, 2026-12-04); see BRAND.md.

Writes mark-light/dark.svg, icon.svg and lockup-*-text.svg (live text). lockup-light/dark.svg are those
lockups with the wordmark outlined in Geist SemiBold (OFL), so they render the same everywhere."""
from pathlib import Path
OUT = Path(__file__).resolve().parent
INK, ACC, INK_D, ACC_D = "#2A2233", "#B0263F", "#E9E3EF", "#F0627A"

def core(ink, acc, string_w):
    return (f'<path d="M15.5 14.1L18 36M33.7 16.8L40 47M48.5 5.9L53 56" stroke="{acc}" stroke-width="{string_w}" '
            f'stroke-linecap="round"/>'
            f'<g transform="rotate(-14 32 10)" fill="{ink}"><rect x="12" y="7" width="40" height="6" rx="3"/>'
            f'<rect x="29" y="2" width="6" height="17" rx="3"/></g>'
            f'<path d="M18 36l22 11-22 11" fill="none" stroke="{ink}" stroke-width="8" stroke-linecap="round" '
            f'stroke-linejoin="round"/><rect x="45" y="53" width="13" height="6" rx="3" fill="{ink}"/>')

def svg(body, vb="0 0 64 64", label="copuppet"):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" role="img" aria-label="{label}">'
            f'<title>{label}</title>{body}</svg>\n')

for name, ink, acc in (("light", INK, ACC), ("dark", INK_D, ACC_D)):
    (OUT / f"mark-{name}.svg").write_text(svg(core(ink, acc, 2.25)), encoding="utf-8")
    text = (f'<text x="74" y="45" font-family="Geist" font-size="40" letter-spacing="-0.8" '
            f'fill="{ink}">copuppet</text>')
    (OUT / f"lockup-{name}-text.svg").write_text(svg(core(ink, acc, 2.25) + text, vb="0 0 262 64"), encoding="utf-8")
# favicon / small icon: thicker strings so they survive 16-32 px; follows the viewer's theme
fav = ('<style>.i{fill:#2A2233;stroke:#2A2233}.a{stroke:#B0263F}@media (prefers-color-scheme:dark)'
       '{.i{fill:#E9E3EF;stroke:#E9E3EF}.a{stroke:#F0627A}}</style>'
       '<path class="a" d="M15.5 14.1L18 36M33.7 16.8L40 47M48.5 5.9L53 56" stroke-width="3.5" stroke-linecap="round"/>'
       '<g transform="rotate(-14 32 10)" class="i" style="stroke:none"><rect x="12" y="7" width="40" height="6" rx="3"/>'
       '<rect x="29" y="2" width="6" height="17" rx="3"/></g>'
       '<path class="i" d="M18 36l22 11-22 11" style="fill:none" stroke-width="8" stroke-linecap="round" '
       'stroke-linejoin="round"/><rect class="i" style="stroke:none" x="45" y="53" width="13" height="6" rx="3"/>')
(OUT / "icon.svg").write_text(svg(fav), encoding="utf-8")
print("built", sorted(p.name for p in OUT.iterdir()))
