#!/usr/bin/env python3
"""
scripts/generate_profile.py
Standard-library-only generator for @exepngsam's animated GitHub profile assets.

Fetches live contribution calendar and public repository data from GitHub
(failing loudly on any fetch/parse error — never fabricating data) and writes:
  - assets/header.svg
  - assets/panels.svg
  - assets/city.svg
  - assets/fish.svg
  - assets/stats.svg
"""

from __future__ import annotations

import html
import json
import math
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

USERNAME = "exepngsam"
ROOT_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT_DIR / "assets"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# Luxury Editorial Palette
BG = "#0a0a0a"
SURFACE = "#100f0d"
SURFACE_DEEP = "#0c0b0a"
BORDER = "#272116"
BORDER_BRIGHT = "#4a3b1f"
GOLD = "#b08d3e"
GOLD_BRIGHT = "#dfc278"
GOLD_PALE = "#ead6a2"
GOLD_MUTED = "#7d652e"
GOLD_DARK = "#3d3017"
IVORY = "#f3ead8"
IVORY_MUTED = "#b6ad9b"
IVORY_DIM = "#756d5f"

FONT_SERIF = "'Playfair Display', 'Cormorant Garamond', 'Cormorant', Georgia, 'Times New Roman', serif"
FONT_SANS = "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
FONT_MONO = "'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"


@dataclass(frozen=True)
class DayEntry:
    date: str
    row: int
    col: int
    level: int
    count: int


@dataclass(frozen=True)
class CalendarStats:
    days: List[DayEntry]
    total_contributions: int
    active_days: int
    empty_days: int
    longest_streak: int
    streak_start: str
    streak_end: str
    best_count: int
    best_date: str
    date_start: str
    date_end: str
    max_col: int


@dataclass(frozen=True)
class RepoInfo:
    name: str
    stars: int
    language: str
    pushed_at: str


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def http_get(
    url: str,
    extra_headers: Optional[Dict[str, str]] = None,
    timeout: int = 20,
    retries: int = 3,
) -> str:
    headers = {"User-Agent": USER_AGENT}
    if extra_headers:
        headers.update(extra_headers)
    last_exc: Optional[Exception] = None
    body = ""
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"HTTP {resp.status} fetching {url}")
                body = resp.read().decode("utf-8", errors="replace")
                break
        except urllib.error.HTTPError as exc:
            last_exc = RuntimeError(f"HTTP {exc.code} fetching {url}: {exc.reason}")
            if exc.code in (400, 401, 403, 404):
                raise last_exc from exc
        except urllib.error.URLError as exc:
            last_exc = RuntimeError(f"Network error fetching {url}: {exc.reason}")
        if attempt < retries:
            time.sleep(2.0 * attempt)
    else:
        assert last_exc is not None
        raise last_exc

    if not body.strip():
        raise RuntimeError(f"Empty response fetching {url}")
    return body


def fetch_contributions(username: str) -> CalendarStats:
    """Fetch and validate the live public GitHub contribution calendar."""
    url = f"https://github.com/users/{username}/contributions"
    raw_html = http_get(url)

    m_total = re.search(r"([0-9,]+)\s+contributions?\s+in\s+the\s+last\s+year", raw_html)
    if not m_total:
        raise RuntimeError(f"Could not parse total contributions heading from {url}")
    total_reported = int(m_total.group(1).replace(",", ""))

    tooltips: Dict[str, str] = {}
    for for_id, tt_body in re.findall(r'for="([^"]+)"[^>]*>(.*?)</tool-tip>', raw_html, re.DOTALL):
        tooltips[for_id] = re.sub(r"\s+", " ", tt_body).strip()

    days: List[DayEntry] = []
    for m in re.finditer(r"<td\b([^>]*)>", raw_html):
        attrs = m.group(1)
        id_m = re.search(r'id="contribution-day-component-(\d+)-(\d+)"', attrs)
        level_m = re.search(r'data-level="(\d+)"', attrs)
        date_m = re.search(r'data-date="(\d{4}-\d{2}-\d{2})"', attrs)
        if not (id_m and level_m and date_m):
            continue

        row = int(id_m.group(1))
        col = int(id_m.group(2))
        level = int(level_m.group(1))
        date_str = date_m.group(1)

        cid = f"contribution-day-component-{row}-{col}"
        if cid not in tooltips:
            raise RuntimeError(f"Missing tooltip for {cid} ({date_str})")

        tt = tooltips[cid]
        count_m = re.search(r"(\d+)\s+contribution", tt)
        count = int(count_m.group(1)) if count_m else 0
        days.append(DayEntry(date=date_str, row=row, col=col, level=level, count=count))

    if len(days) < 360:
        raise RuntimeError(f"Parsed only {len(days)} calendar days from {url}; expected >= 360")

    days.sort(key=lambda d: d.date)
    cell_sum = sum(d.count for d in days)
    if cell_sum != total_reported:
        raise RuntimeError(
            f"Contribution mismatch: GitHub header says {total_reported}, "
            f"but parsed cells sum to {cell_sum}"
        )

    active_days = sum(1 for d in days if d.count > 0)
    empty_days = len(days) - active_days

    best_day = max(days, key=lambda d: (d.count, d.date))

    longest_streak = 0
    best_start = ""
    best_end = ""
    cur_streak = 0
    cur_start = ""
    for d in days:
        if d.count > 0:
            if cur_streak == 0:
                cur_start = d.date
            cur_streak += 1
            if cur_streak >= longest_streak:
                longest_streak = cur_streak
                best_start = cur_start
                best_end = d.date
        else:
            cur_streak = 0
            cur_start = ""

    max_col = max(d.col for d in days)
    return CalendarStats(
        days=days,
        total_contributions=total_reported,
        active_days=active_days,
        empty_days=empty_days,
        longest_streak=longest_streak,
        streak_start=best_start,
        streak_end=best_end,
        best_count=best_day.count,
        best_date=best_day.date,
        date_start=days[0].date,
        date_end=days[-1].date,
        max_col=max_col,
    )


def fetch_repos(username: str) -> Dict[str, RepoInfo]:
    """Fetch public repositories with stars and languages from GitHub API or HTML."""
    api_url = f"https://api.github.com/users/{username}/repos?per_page=100&sort=updated"
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        raw_json = http_get(api_url, extra_headers=headers)
        items = json.loads(raw_json)
        if not isinstance(items, list) or not items:
            raise RuntimeError("Empty repository list returned by GitHub API")
        result: Dict[str, RepoInfo] = {}
        for item in items:
            name = str(item.get("name", "")).strip()
            if not name:
                continue
            result[name] = RepoInfo(
                name=name,
                stars=int(item.get("stargazers_count", 0)),
                language=str(item.get("language") or "Code"),
                pushed_at=str(item.get("pushed_at") or "")[:10],
            )
        return result
    except Exception as api_err:
        # Fallback to tokenless GitHub repositories HTML page if API is rate-limited
        html_url = f"https://github.com/{username}?tab=repositories"
        try:
            page = http_get(html_url)
        except Exception as html_err:
            raise RuntimeError(
                f"Failed to fetch repos via API ({api_err}) and HTML ({html_err})"
            ) from html_err

        result = {}
        blocks = re.split(r'<li\b[^>]*itemprop="owns"[^>]*>', page)[1:]
        for blk in blocks:
            name_m = re.search(r'itemprop="name codeRepository"[^>]*>\s*([^<\s]+)', blk)
            if not name_m:
                continue
            name = html.unescape(name_m.group(1).strip())
            lang_m = re.search(r'itemprop="programmingLanguage"[^>]*>\s*([^<]+)', blk)
            lang = html.unescape(lang_m.group(1).strip()) if lang_m else "Code"
            star_m = re.search(rf'href="/{re.escape(username)}/{re.escape(name)}/stargazers"[^>]*>.*?(\d[\d,]*)', blk, re.DOTALL)
            stars = int(star_m.group(1).replace(",", "")) if star_m else 0
            time_m = re.search(r'<relative-time[^>]*datetime="([^"]+)"', blk)
            pushed = time_m.group(1)[:10] if time_m else ""
            result[name] = RepoInfo(name=name, stars=stars, language=lang, pushed_at=pushed)

        if not result:
            raise RuntimeError(f"Could not parse repositories from {html_url} after API failure ({api_err})")
        return result


def fmt_short_date(date_str: str) -> str:
    if not date_str:
        return "—"
    dt = datetime.strptime(date_str, "%Y-%m-%d")
    return dt.strftime("%b %d, %Y")


def fmt_month_day(date_str: str) -> str:
    if not date_str:
        return "—"
    dt = datetime.strptime(date_str, "%Y-%m-%d")
    return dt.strftime("%b %d")


def validate_svg(svg_text: str, filename: str) -> None:
    try:
        ET.fromstring(svg_text)
    except ET.ParseError as exc:
        raise RuntimeError(f"Malformed SVG generated for {filename}: {exc}") from exc


def corner_marks(x: float, y: float, w: float, h: float, size: float = 12.0, color: str = GOLD, opacity: float = 0.65) -> str:
    x2, y2 = x + w, y + h
    s = size
    return (
        f'<g stroke="{color}" stroke-width="1" fill="none" stroke-opacity="{opacity}">'
        f'<path d="M {x} {y + s} L {x} {y} L {x + s} {y}" />'
        f'<path d="M {x2 - s} {y} L {x2} {y} L {x2} {y + s}" />'
        f'<path d="M {x} {y2 - s} L {x} {y2} L {x + s} {y2}" />'
        f'<path d="M {x2 - s} {y2} L {x2} {y2} L {x2} {y2 - s}" />'
        f"</g>"
    )


def build_header_svg() -> str:
    w, h = 1000, 244
    rng = random.Random(2029)

    stars_markup: List[str] = []
    # Pinpoint stars avoiding the center title block
    placed = 0
    while placed < 48:
        sx = rng.uniform(28, w - 28)
        sy = rng.uniform(20, h - 20)
        if 275 <= sx <= 725 and 60 <= sy <= 190:
            continue
        r = rng.uniform(0.55, 1.35)
        color = GOLD_PALE if placed % 3 == 0 else IVORY
        lo = rng.uniform(0.12, 0.28)
        hi = rng.uniform(0.65, 0.95)
        dur = rng.uniform(3.4, 6.8)
        begin = rng.uniform(0.0, 5.0)
        stars_markup.append(
            f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="{r:.2f}" fill="{color}" opacity="{lo:.2f}">'
            f'<animate attributeName="opacity" values="{lo:.2f};{hi:.2f};{lo:.2f}" '
            f'dur="{dur:.2f}s" begin="{begin:.2f}s" repeatCount="indefinite" />'
            f"</circle>"
        )
        placed += 1

    # Four subtle 4-point diamond glints in outer quadrants
    glints = [(118, 60, 6.5, 4.8, 0.4), (884, 56, 7.0, 5.4, 1.9), (146, 186, 5.5, 6.1, 3.1), (852, 182, 6.0, 5.2, 2.3)]
    for gx, gy, gs, gd, gb in glints:
        d = (
            f"M {gx} {gy - gs} Q {gx} {gy} {gx + gs} {gy} "
            f"Q {gx} {gy} {gx} {gy + gs} Q {gx} {gy} {gx - gs} {gy} "
            f"Q {gx} {gy} {gx} {gy - gs} Z"
        )
        stars_markup.append(
            f'<path d="{d}" fill="{GOLD_BRIGHT}" opacity="0.25">'
            f'<animate attributeName="opacity" values="0.2;0.88;0.2" dur="{gd}s" begin="{gb}s" repeatCount="indefinite" />'
            f"</path>"
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Sam — AI and ML Engineer">
  <defs>
    <clipPath id="hdrClip">
      <rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="8" />
    </clipPath>
    <radialGradient id="hdrGlow" cx="50%" cy="48%" r="62%">
      <stop offset="0%" stop-color="#1a150c" />
      <stop offset="55%" stop-color="#0e0d0b" />
      <stop offset="100%" stop-color="{BG}" />
    </radialGradient>
    <linearGradient id="goldSweep" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{GOLD}" stop-opacity="0" />
      <stop offset="42%" stop-color="{GOLD}" stop-opacity="0.09" />
      <stop offset="50%" stop-color="{GOLD_PALE}" stop-opacity="0.16" />
      <stop offset="58%" stop-color="{GOLD}" stop-opacity="0.09" />
      <stop offset="100%" stop-color="{GOLD}" stop-opacity="0" />
    </linearGradient>
    <linearGradient id="nameGrad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#fbf5e8" />
      <stop offset="68%" stop-color="{IVORY}" />
      <stop offset="100%" stop-color="#cbb88c" />
    </linearGradient>
    <linearGradient id="ruleFade" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{GOLD}" stop-opacity="0" />
      <stop offset="50%" stop-color="{GOLD_BRIGHT}" stop-opacity="0.85" />
      <stop offset="100%" stop-color="{GOLD}" stop-opacity="0" />
    </linearGradient>
    <linearGradient id="rimShimmer" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{GOLD}" stop-opacity="0" />
      <stop offset="50%" stop-color="{GOLD_PALE}" stop-opacity="0.9" />
      <stop offset="100%" stop-color="{GOLD}" stop-opacity="0" />
    </linearGradient>
  </defs>

  <rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="8" fill="url(#hdrGlow)" stroke="{BORDER}" stroke-width="1" />

  <g clip-path="url(#hdrClip)">
    {"".join(stars_markup)}

    <!-- Slow champagne gold light sweep -->
    <g transform="rotate(-16 500 150)">
      <rect x="-420" y="-120" width="300" height="560" fill="url(#goldSweep)">
        <animateTransform attributeName="transform" type="translate" from="0 0" to="1760 0" dur="10s" repeatCount="indefinite" />
      </rect>
    </g>

    <!-- Subtle top hairline shimmer -->
    <rect x="-260" y="1" width="260" height="1.5" fill="url(#rimShimmer)">
      <animate attributeName="x" from="-260" to="1040" dur="10s" repeatCount="indefinite" />
    </rect>
  </g>

  {corner_marks(16, 16, w - 32, h - 32, size=12, color=GOLD, opacity=0.55)}

  <!-- Floating serif name & editorial title -->
  <g>
    <animateTransform attributeName="transform" type="translate" values="0 0; 0 -3; 0 0" dur="6.8s"
      keyTimes="0;0.5;1" calcMode="spline" keySplines="0.45 0 0.55 1;0.45 0 0.55 1" repeatCount="indefinite" />

    <text x="500" y="64" text-anchor="middle" fill="{GOLD}" font-family="{FONT_SANS}"
      font-size="10.5" font-weight="500" letter-spacing="4.6">EXEPNGSAM  ·  ATELIER &amp; ENGINEERING</text>

    <text x="500" y="120" text-anchor="middle" fill="url(#nameGrad)" font-family="{FONT_SERIF}"
      font-size="56" font-weight="500" letter-spacing="2.4">Sam</text>

    <!-- Centered gold ornament rule -->
    <rect x="360" y="140" width="280" height="1" fill="url(#ruleFade)" />
    <polygon points="500,136.5 503.5,140.5 500,144.5 496.5,140.5" fill="{GOLD_BRIGHT}" />

    <text x="500" y="172" text-anchor="middle" fill="{IVORY_MUTED}" font-family="{FONT_SANS}"
      font-size="13.5" font-weight="400" letter-spacing="0.8">AI &amp; ML Engineer  ·  B.Tech CSE (AI/ML) ’29  ·  ITER Bhubaneswar</text>
  </g>

  <text x="500" y="214" text-anchor="middle" fill="{GOLD_MUTED}" font-family="{FONT_SANS}"
    font-size="10" font-weight="500" letter-spacing="3.6">SOUMYAJIT19S.IN</text>
</svg>'''


def build_panels_svg(repos: Dict[str, RepoInfo]) -> str:
    w, h = 1000, 344
    pw, gap = 320, 20
    xs = [0, pw + gap, 2 * (pw + gap)]

    total_stars = sum(r.stars for r in repos.values())
    public_repo_count = len(repos)

    def panel_shell(x: float, idx_label: str, title: str, begin_s: float) -> str:
        return f'''
    <rect x="{x}" y="0" width="{pw}" height="{h}" rx="8" fill="url(#panelGlass)" stroke="{BORDER}" stroke-width="1" />
    <line x1="{x + 20}" y1="1" x2="{x + pw - 20}" y2="1" stroke="url(#topSpec)" stroke-width="1" />
    <circle cx="{x + 26}" cy="32" r="2.2" fill="{GOLD_BRIGHT}" opacity="0.4">
      <animate attributeName="opacity" values="0.35;0.95;0.35" dur="4.2s" begin="{begin_s:.1f}s" repeatCount="indefinite" />
    </circle>
    <text x="{x + 36}" y="35.5" fill="{GOLD}" font-family="{FONT_SANS}" font-size="9.5" font-weight="600" letter-spacing="2.8">{esc(idx_label)}</text>
    <text x="{x + 24}" y="72" fill="{IVORY}" font-family="{FONT_SERIF}" font-size="25" font-weight="500" letter-spacing="0.4">{esc(title)}</text>
    <line x1="{x + 24}" y1="88" x2="{x + pw - 24}" y2="88" stroke="{BORDER}" stroke-width="1" />'''

    # Panel 1: About
    p1x = xs[0]
    p1_kv = [
        ("HANDLE", f"@{USERNAME}"),
        ("PORTFOLIO", "soumyajit19s.in"),
        ("PUBLIC REPOS", f"{public_repo_count}"),
        ("EARNED STARS", f"{total_stars}"),
    ]
    p1_rows = []
    for i, (k, v) in enumerate(p1_kv):
        ry = 224 + i * 26
        p1_rows.append(
            f'<text x="{p1x + 24}" y="{ry}" fill="{IVORY_DIM}" font-family="{FONT_SANS}" font-size="10" letter-spacing="1.6">{esc(k)}</text>'
            f'<text x="{p1x + pw - 24}" y="{ry}" text-anchor="end" fill="{IVORY}" font-family="{FONT_MONO}" font-size="11.5">{esc(v)}</text>'
        )

    p1 = (
        panel_shell(p1x, "01 / ABOUT", "Profile", 0.0)
        + f'''
    <text x="{p1x + 24}" y="118" fill="{IVORY}" font-family="{FONT_SANS}" font-size="13.5" font-weight="500">Sam</text>
    <text x="{p1x + 24}" y="140" fill="{IVORY_MUTED}" font-family="{FONT_SANS}" font-size="12.5">AI &amp; ML Engineer</text>
    <text x="{p1x + 24}" y="162" fill="{IVORY_MUTED}" font-family="{FONT_SANS}" font-size="12.5">B.Tech CSE (AI/ML), Class of 2029</text>
    <text x="{p1x + 24}" y="184" fill="{GOLD_MUTED}" font-family="{FONT_SANS}" font-size="12">ITER Bhubaneswar</text>
    <line x1="{p1x + 24}" y1="201" x2="{p1x + pw - 24}" y2="201" stroke="{BORDER}" stroke-width="1" />
    {"".join(p1_rows)}'''
    )

    # Panel 2: Stack
    p2x = xs[1]
    stack_groups = [
        ("INTERFACE", "TypeScript · Next.js · React · Tailwind"),
        ("INTELLIGENCE & API", "Python · FastAPI"),
        ("DATA & CLOUD", "PostgreSQL · Supabase · AWS · Docker"),
    ]
    p2_blocks = []
    for i, (label, items) in enumerate(stack_groups):
        by = 118 + i * 64
        divider = (
            f'<line x1="{p2x + 24}" y1="{by + 40}" x2="{p2x + pw - 24}" y2="{by + 40}" stroke="#1c1810" stroke-width="1" />'
            if i < len(stack_groups) - 1
            else ""
        )
        p2_blocks.append(
            f'<text x="{p2x + 24}" y="{by}" fill="{GOLD}" font-family="{FONT_SANS}" font-size="9.5" font-weight="600" letter-spacing="2.2">{esc(label)}</text>'
            f'<text x="{p2x + 24}" y="{by + 21}" fill="{IVORY}" font-family="{FONT_SANS}" font-size="12.5" letter-spacing="0.2">{esc(items)}</text>'
            + divider
        )

    p2 = (
        panel_shell(p2x, "02 / STACK", "Architecture", 1.3)
        + "".join(p2_blocks)
        + f'''
    <line x1="{p2x + 24}" y1="292" x2="{p2x + pw - 24}" y2="292" stroke="{BORDER}" stroke-width="1" />
    <text x="{p2x + 24}" y="314" fill="{IVORY_DIM}" font-family="{FONT_SANS}" font-size="10.5" letter-spacing="0.4">End-to-end AI systems &amp; serverless infrastructure</text>'''
    )

    # Panel 3: Selected Work (100% live-ranked from public repos)
    p3x = xs[2]
    project_repos = [r for r in repos.values() if r.name.lower() != USERNAME.lower()]
    if not project_repos:
        project_repos = list(repos.values())

    ranked_by_stars = sorted(
        project_repos,
        key=lambda r: (r.stars, r.pushed_at),
        reverse=True,
    )
    top_repos = ranked_by_stars[:6]
    top_names = {r.name for r in top_repos}

    remaining_recent = sorted(
        [r for r in project_repos if r.name not in top_names],
        key=lambda r: r.pushed_at,
        reverse=True,
    )
    if not remaining_recent:
        remaining_recent = sorted(project_repos, key=lambda r: r.pushed_at, reverse=True)
    recent_names = [r.name for r in remaining_recent[:2]]

    work_rows = []
    for i, info in enumerate(top_repos):
        ry = 118 + i * 28
        work_rows.append(
            f'<text x="{p3x + 24}" y="{ry}" fill="{IVORY}" font-family="{FONT_SANS}" font-size="12.5" font-weight="500">{esc(info.name)}</text>'
            f'<text x="{p3x + pw - 24}" y="{ry}" text-anchor="end" fill="{GOLD_BRIGHT}" font-family="{FONT_MONO}" font-size="11">'
            f'&#9733; {info.stars} <tspan fill="{IVORY_DIM}">· {esc(info.language)}</tspan></text>'
        )

    recent_text = " · ".join(recent_names)
    p3 = (
        panel_shell(p3x, "03 / SELECTED WORK", "Flagship Builds", 2.6)
        + "".join(work_rows)
        + f'''
    <line x1="{p3x + 24}" y1="284" x2="{p3x + pw - 24}" y2="284" stroke="{BORDER}" stroke-width="1" />
    <text x="{p3x + 24}" y="303" fill="{GOLD}" font-family="{FONT_SANS}" font-size="9" font-weight="600" letter-spacing="2.2">RECENT</text>
    <text x="{p3x + 24}" y="320" fill="{IVORY_MUTED}" font-family="{FONT_SANS}" font-size="11">{esc(recent_text)}</text>'''
    )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="About, Stack, and Selected Work">
  <defs>
    <linearGradient id="panelGlass" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#13110d" />
      <stop offset="100%" stop-color="{BG}" />
    </linearGradient>
    <linearGradient id="topSpec" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{GOLD}" stop-opacity="0" />
      <stop offset="50%" stop-color="{GOLD_PALE}" stop-opacity="0.5" />
      <stop offset="100%" stop-color="{GOLD}" stop-opacity="0" />
    </linearGradient>
  </defs>
  <rect x="0" y="0" width="{w}" height="{h}" fill="{BG}" />
  {p1}
  {p2}
  {p3}
</svg>'''


def build_city_svg(cal: CalendarStats) -> str:
    w, h = 1000, 586
    tw = 14.2
    th = 7.1
    origin_x = 172.0
    origin_y = 120.0

    # Subtle base plinth shadow beneath the entire 53x7 island
    def iso_center(col: float, row: float) -> Tuple[float, float]:
        return origin_x + (col - row) * tw, origin_y + (col + row) * th

    p_top = iso_center(-0.6, -0.6)
    p_right = iso_center(cal.max_col + 0.6, -0.6)
    p_bot = iso_center(cal.max_col + 0.6, 6.6)
    p_left = iso_center(-0.6, 6.6)
    island_pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in (p_top, p_right, p_bot, p_left))

    # Painter's order: back to front
    sorted_days = sorted(cal.days, key=lambda d: (d.col + d.row, d.col))

    bw = tw * 0.83
    bh = th * 0.83
    buildings: List[str] = []

    for d in sorted_days:
        cx, cy = iso_center(d.col, d.row)
        is_peak = d.date == cal.best_date and d.count > 0

        if d.count == 0:
            bh_px = 3.6
            top_col = "#151310"
            left_col = "#100e0c"
            right_col = "#0c0b09"
            stroke_col = "#241f17"
        else:
            bh_px = 10.0 + min(116.0, d.count * 3.1 + 4.0 * math.sqrt(d.count))
            if d.level >= 4 or d.count >= 20:
                top_col = "#e5c675"
                left_col = "#362914"
                right_col = "#231b0d"
                stroke_col = "#9b7a33"
            elif d.level == 3 or d.count >= 8:
                top_col = "#c39d49"
                left_col = "#2c2211"
                right_col = "#1d160b"
                stroke_col = "#735a24"
            elif d.level == 2 or d.count >= 3:
                top_col = "#987935"
                left_col = "#241c0e"
                right_col = "#181209"
                stroke_col = "#56431c"
            else:
                top_col = "#725a27"
                left_col = "#1d170c"
                right_col = "#130f08"
                stroke_col = "#423416"

        # Bottom vertices
        bl_x, bl_y = cx - bw, cy
        bb_x, bb_y = cx, cy + bh
        br_x, br_y = cx + bw, cy

        # Roof vertices
        rt_x, rt_y = cx, cy - bh - bh_px
        rr_x, rr_y = cx + bw, cy - bh_px
        rb_x, rb_y = cx, cy + bh - bh_px
        rl_x, rl_y = cx - bw, cy - bh_px

        left_pts = f"{rl_x:.1f},{rl_y:.1f} {rb_x:.1f},{rb_y:.1f} {bb_x:.1f},{bb_y:.1f} {bl_x:.1f},{bl_y:.1f}"
        right_pts = f"{rb_x:.1f},{rb_y:.1f} {rr_x:.1f},{rr_y:.1f} {br_x:.1f},{br_y:.1f} {bb_x:.1f},{bb_y:.1f}"
        roof_pts = f"{rt_x:.1f},{rt_y:.1f} {rr_x:.1f},{rr_y:.1f} {rb_x:.1f},{rb_y:.1f} {rl_x:.1f},{rl_y:.1f}"

        parts = [
            f'<polygon points="{left_pts}" fill="{left_col}" stroke="{stroke_col}" stroke-width="0.45" />',
            f'<polygon points="{right_pts}" fill="{right_col}" stroke="{stroke_col}" stroke-width="0.45" />',
            f'<polygon points="{roof_pts}" fill="{top_col}" stroke="{stroke_col}" stroke-width="0.5" />',
        ]

        # Gold-lit windows on active towers
        if d.count > 0 and bh_px >= 16.0:
            floor_step = 7.2
            z_start = 4.5
            z_end = bh_px - 4.0
            floor_idx = 0
            z = z_start
            while z <= z_end:
                for col_idx, u in enumerate((0.26, 0.64)):
                    u2 = u + 0.14
                    win_h = 3.2
                    seed = (d.col * 31 + d.row * 17 + floor_idx * 13 + col_idx * 7) % 11
                    is_lit_l = seed != 0
                    is_lit_r = ((seed + 3) % 9) != 0

                    # Left face window (u along L -> B)
                    if is_lit_l:
                        lx1 = bl_x + u * bw
                        ly1 = bl_y + u * bh - z
                        lx2 = bl_x + u2 * bw
                        ly2 = bl_y + u2 * bh - z
                        w_col = GOLD_PALE if seed % 5 == 0 else GOLD_BRIGHT
                        anim = ""
                        if (seed + d.col) % 4 == 0:
                            dur = 3.5 + (seed % 4) * 0.9
                            beg = (d.col * 0.3 + floor_idx * 0.5) % 4.0
                            anim = f'<animate attributeName="opacity" values="0.95;0.38;0.95" dur="{dur:.1f}s" begin="{beg:.1f}s" repeatCount="indefinite" />'
                        parts.append(
                            f'<polygon points="{lx1:.1f},{ly1:.1f} {lx2:.1f},{ly2:.1f} '
                            f'{lx2:.1f},{ly2 - win_h:.1f} {lx1:.1f},{ly1 - win_h:.1f}" '
                            f'fill="{w_col}" opacity="0.88">{anim}</polygon>'
                        )

                    # Right face window (u along B -> R)
                    if is_lit_r:
                        rx1 = bb_x + u * bw
                        ry1 = bb_y - u * bh - z
                        rx2 = bb_x + u2 * bw
                        ry2 = bb_y - u2 * bh - z
                        w_col = GOLD_BRIGHT if seed % 4 == 0 else GOLD
                        parts.append(
                            f'<polygon points="{rx1:.1f},{ry1:.1f} {rx2:.1f},{ry2:.1f} '
                            f'{rx2:.1f},{ry2 - win_h:.1f} {rx1:.1f},{ry1 - win_h:.1f}" '
                            f'fill="{w_col}" opacity="0.72" />'
                        )
                z += floor_step
                floor_idx += 1

        # Architectural spire & beacon on the single tallest peak day
        if is_peak:
            roof_cx = cx
            roof_cy = cy - bh_px
            parts.append(
                f'<line x1="{roof_cx:.1f}" y1="{roof_cy:.1f}" x2="{roof_cx:.1f}" y2="{roof_cy - 18:.1f}" '
                f'stroke="{GOLD_PALE}" stroke-width="1.1" />'
                f'<circle cx="{roof_cx:.1f}" cy="{roof_cy - 19:.1f}" r="2.2" fill="{IVORY}">'
                f'<animate attributeName="opacity" values="1;0.35;1" dur="2.6s" repeatCount="indefinite" />'
                f"</circle>"
            )

        buildings.append("".join(parts))

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="3D Isometric Contribution City">
  <defs>
    <radialGradient id="cityAmb" cx="56%" cy="54%" r="55%">
      <stop offset="0%" stop-color="#19140b" />
      <stop offset="65%" stop-color="#0d0c0a" />
      <stop offset="100%" stop-color="{BG}" />
    </radialGradient>
  </defs>

  <rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="8" fill="url(#cityAmb)" stroke="{BORDER}" stroke-width="1" />

  <!-- Editorial Header -->
  <text x="34" y="38" fill="{GOLD}" font-family="{FONT_SANS}" font-size="9.5" font-weight="600" letter-spacing="2.8">04 / CONTRIBUTION METROPOLIS</text>
  <text x="34" y="68" fill="{IVORY}" font-family="{FONT_SERIF}" font-size="25" font-weight="500">{len(cal.days)} Days in Isometric Gold</text>

  <text x="{w - 34}" y="40" text-anchor="end" fill="{IVORY_DIM}" font-family="{FONT_SANS}" font-size="10" letter-spacing="1.8">PEAK TOWER</text>
  <text x="{w - 34}" y="62" text-anchor="end" fill="{GOLD_BRIGHT}" font-family="{FONT_MONO}" font-size="13">{cal.best_count} commits · {esc(cal.best_date)}</text>

  <!-- Isometric Island Base -->
  <polygon points="{island_pts}" fill="#0c0b09" stroke="#231d13" stroke-width="1" />

  <!-- City Buildings (Back-to-Front Painter Order) -->
  <g>
    {"".join(buildings)}
  </g>

  <!-- Bottom Scale & Date Span -->
  <line x1="34" y1="{h - 46}" x2="{w - 34}" y2="{h - 46}" stroke="{BORDER}" stroke-width="1" />
  <text x="34" y="{h - 21}" fill="{IVORY_DIM}" font-family="{FONT_SANS}" font-size="10.5" letter-spacing="1.2">{esc(fmt_short_date(cal.date_start))} — {esc(fmt_short_date(cal.date_end))}</text>

  <g transform="translate({w - 274}, {h - 30})">
    <text x="0" y="9" fill="{IVORY_DIM}" font-family="{FONT_SANS}" font-size="10" letter-spacing="1.2">PLINTH</text>
    <rect x="48" y="0" width="11" height="11" rx="2" fill="#151310" stroke="#292319" stroke-width="0.8" />
    <rect x="65" y="0" width="11" height="11" rx="2" fill="#725a27" />
    <rect x="82" y="0" width="11" height="11" rx="2" fill="#987935" />
    <rect x="99" y="0" width="11" height="11" rx="2" fill="#c39d49" />
    <rect x="116" y="0" width="11" height="11" rx="2" fill="#e5c675" />
    <text x="135" y="9" fill="{GOLD_BRIGHT}" font-family="{FONT_SANS}" font-size="10" letter-spacing="1.2">GOLD TOWER</text>
  </g>
</svg>'''


def _quad_bezier_len(p0: Tuple[float, float], p1: Tuple[float, float], p2: Tuple[float, float], steps: int = 24) -> float:
    total = 0.0
    prev = p0
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0]
        y = mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1]
        total += math.hypot(x - prev[0], y - prev[1])
        prev = (x, y)
    return total


def build_fish_svg(cal: CalendarStats) -> str:
    w, h = 1000, 254
    cols = cal.max_col + 1  # 53
    cell = 13.5
    gap = 3.5
    step = cell + gap
    grid_w = cols * step - gap
    x0 = (w - grid_w) / 2.0
    y0 = 88.0

    day_map: Dict[Tuple[int, int], DayEntry] = {(d.col, d.row): d for d in cal.days}

    def cell_center(c: int, r: int) -> Tuple[float, float]:
        return x0 + c * step + cell / 2.0, y0 + r * step + cell / 2.0

    # Build serpentine swim path across all columns (0..cols-1) and rows (0..6)
    # recording exact cumulative arc length at every (col, row) center.
    dur_s = 38.0
    path_cmds: List[str] = []
    cum_dist = 0.0
    arrival_dist: Dict[Tuple[int, int], float] = {}

    prev_pt: Optional[Tuple[float, float]] = None
    for c in range(cols):
        row_seq = range(0, 7) if (c % 2 == 0) else range(6, -1, -1)
        for idx_r, r in enumerate(row_seq):
            pt = cell_center(c, r)
            if prev_pt is None:
                path_cmds.append(f"M {pt[0]:.2f} {pt[1]:.2f}")
            elif idx_r == 0:
                # Smooth quadratic U-turn from previous column end
                ctrl_y = (pt[1] + 11.5) if (c % 2 == 1) else (pt[1] - 11.5)
                ctrl = ((prev_pt[0] + pt[0]) / 2.0, ctrl_y)
                cum_dist += _quad_bezier_len(prev_pt, ctrl, pt)
                path_cmds.append(f"Q {ctrl[0]:.2f} {ctrl[1]:.2f} {pt[0]:.2f} {pt[1]:.2f}")
            else:
                cum_dist += math.hypot(pt[0] - prev_pt[0], pt[1] - prev_pt[1])
                path_cmds.append(f"L {pt[0]:.2f} {pt[1]:.2f}")

            arrival_dist[(c, r)] = cum_dist
            prev_pt = pt

    total_len = max(cum_dist, 1.0)
    swim_path = " ".join(path_cmds)

    # Month axis labels positioned above first column of each month
    month_first_cols: List[Tuple[int, str]] = []
    seen_months = set()
    for d in cal.days:
        ym = d.date[:7]
        if ym in seen_months:
            continue
        seen_months.add(ym)
        m_name = datetime.strptime(d.date, "%Y-%m-%d").strftime("%b").upper()
        month_first_cols.append((d.col, m_name))

    month_labels: List[str] = []
    last_label_x = -100.0
    for idx_m, (m_col, m_name) in enumerate(month_first_cols):
        # Drop cramped leading partial month (e.g. Dec 21) if next month starts <= 2 cols later
        if idx_m == 0 and len(month_first_cols) > 1 and (month_first_cols[1][0] - m_col) <= 2:
            continue
        mx = x0 + m_col * step
        if mx - last_label_x >= 32.0:
            month_labels.append(
                f'<text x="{mx:.1f}" y="76" fill="{IVORY_DIM}" font-family="{FONT_SANS}" '
                f'font-size="9" letter-spacing="1.2">{m_name}</text>'
            )
            last_label_x = mx

    # Render grid cells
    level_colors = {
        1: ("#59451d", "#725927"),
        2: ("#87692b", "#a27f37"),
        3: ("#b08d3e", "#cca752"),
        4: ("#dfc278", "#f3ead8"),
    }

    empty_cells_svg: List[str] = []
    active_cells_svg: List[str] = []
    half = cell / 2.0

    for c in range(cols):
        for r in range(7):
            d = day_map.get((c, r))
            if d is None:
                continue
            cx, cy = cell_center(c, r)

            if d.count > 0:
                fill_c, stroke_c = level_colors.get(d.level, ("#b08d3e", "#dfc278"))
                # Active cells remain completely untouched
                active_cells_svg.append(
                    f'<rect x="{cx - half:.2f}" y="{cy - half:.2f}" width="{cell}" height="{cell}" '
                    f'rx="2.8" fill="{fill_c}" stroke="{stroke_c}" stroke-width="0.7" />'
                )
            else:
                t_hit = arrival_dist[(c, r)] / total_len
                t_pre = max(0.0001, t_hit - 0.0022)
                t_pop = min(0.9945, t_hit + 0.0018)
                t_gone = min(0.9965, t_hit + 0.0075)
                t_reset = 0.9985

                # Ensure strictly monotonic keyTimes
                t_pop = max(t_pre + 0.0005, t_pop)
                t_gone = max(t_pop + 0.0005, t_gone)
                t_reset = max(t_gone + 0.0005, t_reset)

                kt = f"0;{t_pre:.5f};{t_pop:.5f};{t_gone:.5f};{t_reset:.5f};1"
                empty_cells_svg.append(
                    f'<g transform="translate({cx:.2f},{cy:.2f})">'
                    f'<g>'
                    f'<rect x="{-half:.2f}" y="{-half:.2f}" width="{cell}" height="{cell}" rx="2.8" '
                    f'fill="#161410" stroke="#2a241a" stroke-width="0.8">'
                    f'<animate attributeName="fill" values="#161410;#161410;{GOLD_BRIGHT};#161410;#161410;#161410" '
                    f'keyTimes="{kt}" dur="{dur_s}s" repeatCount="indefinite" />'
                    f'</rect>'
                    f'<animateTransform attributeName="transform" type="scale" '
                    f'values="1;1;1.28;0.15;0.15;1" keyTimes="{kt}" dur="{dur_s}s" repeatCount="indefinite" />'
                    f'<animate attributeName="opacity" '
                    f'values="1;1;1;0.06;0.06;1" keyTimes="{kt}" dur="{dur_s}s" repeatCount="indefinite" />'
                    f"</g>"
                    f'<circle cx="0" cy="0" r="4" fill="none" stroke="{GOLD_BRIGHT}" stroke-width="1.1" opacity="0">'
                    f'<animate attributeName="r" values="4;4;9.5;11.5;11.5;4" keyTimes="{kt}" dur="{dur_s}s" repeatCount="indefinite" />'
                    f'<animate attributeName="opacity" values="0;0;0.85;0;0;0" keyTimes="{kt}" dur="{dur_s}s" repeatCount="indefinite" />'
                    f"</circle>"
                    f"</g>"
                )

    # Luxury champagne-gold fish facing +X so rotate="auto" steers cleanly
    fish_markup = f'''
  <g opacity="0">
    <animate attributeName="opacity" values="0;1;1;0" keyTimes="0;0.004;0.996;1" dur="{dur_s}s" repeatCount="indefinite" />
    <animateMotion dur="{dur_s}s" repeatCount="indefinite" rotate="auto" calcMode="paced" path="{swim_path}" />
    <!-- Soft golden aura -->
    <circle cx="-1" cy="0" r="13" fill="url(#fishAura)" />
    <!-- Flowing wagging tail fin -->
    <g transform="translate(-8.5,0)">
      <path d="M 0 0 L -9.5 -6.5 Q -5.5 0 -9.5 6.5 Z" fill="{GOLD_BRIGHT}" stroke="{BG}" stroke-width="0.5" opacity="0.95">
        <animateTransform attributeName="transform" type="rotate" values="-16 0 0;16 0 0;-16 0 0" dur="0.52s" repeatCount="indefinite" />
      </path>
    </g>
    <!-- Pectoral fins -->
    <path d="M 1.5 -3.8 Q -2.2 -8.8 -5.8 -5.5 Z" fill="{GOLD}" stroke="{BG}" stroke-width="0.4" opacity="0.85" />
    <path d="M 1.5 3.8 Q -2.2 8.8 -5.8 5.5 Z" fill="{GOLD}" stroke="{BG}" stroke-width="0.4" opacity="0.85" />
    <!-- Sleek body -->
    <path d="M 11.5 0 C 6.8 -5.6, -2.8 -5.2, -9 0 C -2.8 5.2, 6.8 5.6, 11.5 0 Z"
      fill="url(#fishBody)" stroke="{BG}" stroke-width="0.9" />
    <path d="M 11.5 0 C 6.8 -5.6, -2.8 -5.2, -9 0 C -2.8 5.2, 6.8 5.6, 11.5 0 Z"
      fill="none" stroke="{GOLD_PALE}" stroke-width="0.65" />
    <!-- Dorsal highlight & eye -->
    <path d="M 5.5 0 C 1.5 -2, -2.8 -1.6, -5.5 0" fill="none" stroke="{IVORY}" stroke-width="0.8" opacity="0.8" />
    <circle cx="6.8" cy="-1.4" r="1.2" fill="{BG}" />
    <circle cx="7.2" cy="-1.6" r="0.4" fill="{IVORY}" />
  </g>'''

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Animated Fish Eating Empty Contribution Days">
  <defs>
    <radialGradient id="fishAura" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{GOLD_BRIGHT}" stop-opacity="0.38" />
      <stop offset="100%" stop-color="{GOLD}" stop-opacity="0" />
    </radialGradient>
    <linearGradient id="fishBody" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{GOLD}" />
      <stop offset="55%" stop-color="{GOLD_PALE}" />
      <stop offset="100%" stop-color="{IVORY}" />
    </linearGradient>
  </defs>

  <rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="8" fill="{BG}" stroke="{BORDER}" stroke-width="1" />

  <!-- Header -->
  <text x="34" y="34" fill="{GOLD}" font-family="{FONT_SANS}" font-size="9.5" font-weight="600" letter-spacing="2.8">05 / CONTRIBUTION STREAM</text>
  <text x="34" y="59" fill="{IVORY}" font-family="{FONT_SERIF}" font-size="22" font-weight="500">Serpentine Passage</text>

  <g transform="translate({w - 305}, 42)">
    <rect x="0" y="-9" width="10" height="10" rx="2" fill="#161410" stroke="#2a241a" stroke-width="0.9" />
    <text x="16" y="0" fill="{IVORY_DIM}" font-family="{FONT_SANS}" font-size="10" letter-spacing="1.1">EMPTY · CONSUMED</text>
    <rect x="148" y="-9" width="10" height="10" rx="2" fill="{GOLD}" stroke="{GOLD_BRIGHT}" stroke-width="0.7" />
    <text x="164" y="0" fill="{GOLD_BRIGHT}" font-family="{FONT_SANS}" font-size="10" letter-spacing="1.1">ACTIVE · PRESERVED</text>
  </g>

  <!-- Month Labels -->
  {"".join(month_labels)}

  <!-- Subtle Swim Guide Track -->
  <path d="{swim_path}" fill="none" stroke="#1a1610" stroke-width="0.8" stroke-dasharray="2 4" opacity="0.65" />

  <!-- Empty Day Cells (Pop & Fade when fish passes) -->
  <g>
    {"".join(empty_cells_svg)}
  </g>

  <!-- Active Day Cells (Untouched Gold) -->
  <g>
    {"".join(active_cells_svg)}
  </g>

  <!-- Animated Fish -->
  {fish_markup}

  <!-- Bottom Summary Line -->
  <line x1="34" y1="{h - 34}" x2="{w - 34}" y2="{h - 34}" stroke="{BORDER}" stroke-width="1" />
  <text x="34" y="{h - 14}" fill="{IVORY_DIM}" font-family="{FONT_SANS}" font-size="10" letter-spacing="1.5">{cal.empty_days} EMPTY DAYS CONSUMED PER CYCLE  ·  {cal.active_days} ACTIVE DAYS PRESERVED</text>
  <text x="{w - 34}" y="{h - 14}" text-anchor="end" fill="{GOLD_MUTED}" font-family="{FONT_MONO}" font-size="10">CYCLE {int(dur_s)}S · SMIL</text>
</svg>'''


def build_stats_svg(cal: CalendarStats) -> str:
    w, h = 1000, 158
    active_pct = (cal.active_days / len(cal.days) * 100.0) if cal.days else 0.0
    if cal.longest_streak <= 0:
        streak_sub = "No active streak"
    elif cal.streak_start == cal.streak_end:
        streak_sub = fmt_month_day(cal.streak_start)
    else:
        streak_sub = f"{fmt_month_day(cal.streak_start)} – {fmt_month_day(cal.streak_end)}"

    metrics = [
        ("TOTAL CONTRIBUTIONS", str(cal.total_contributions), f"Past {len(cal.days)} days", IVORY),
        ("ACTIVE DAYS", str(cal.active_days), f"{active_pct:.1f}% of calendar", GOLD_BRIGHT),
        ("EMPTY DAYS", str(cal.empty_days), "Consumed in stream", IVORY_MUTED),
        ("LONGEST STREAK", f"{cal.longest_streak}d", streak_sub, IVORY),
        ("BEST DAY", str(cal.best_count), cal.best_date, GOLD_BRIGHT),
    ]

    col_w = w / len(metrics)
    cols_svg: List[str] = []
    for i, (label, val, sub, val_color) in enumerate(metrics):
        cx = i * col_w + col_w / 2.0
        sep = (
            f'<line x1="{i * col_w:.1f}" y1="50" x2="{i * col_w:.1f}" y2="140" stroke="{BORDER}" stroke-width="1" />'
            if i > 0
            else ""
        )
        cols_svg.append(
            sep
            + f'<text x="{cx:.1f}" y="68" text-anchor="middle" fill="{GOLD}" font-family="{FONT_SANS}" '
            f'font-size="9.5" font-weight="600" letter-spacing="2.2">{esc(label)}</text>'
            f'<text x="{cx:.1f}" y="112" text-anchor="middle" fill="{val_color}" font-family="{FONT_SERIF}" '
            f'font-size="38" font-weight="500">{esc(val)}</text>'
            f'<text x="{cx:.1f}" y="135" text-anchor="middle" fill="{IVORY_DIM}" font-family="{FONT_SANS}" '
            f'font-size="11">{esc(sub)}</text>'
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Live GitHub Contribution Statistics">
  <defs>
    <clipPath id="statsClip">
      <rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="8" />
    </clipPath>
    <linearGradient id="statsShimmer" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{GOLD}" stop-opacity="0" />
      <stop offset="50%" stop-color="{GOLD_PALE}" stop-opacity="0.85" />
      <stop offset="100%" stop-color="{GOLD}" stop-opacity="0" />
    </linearGradient>
  </defs>

  <rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="8" fill="{BG}" stroke="{BORDER}" stroke-width="1" />

  <text x="30" y="29" fill="{GOLD}" font-family="{FONT_SANS}" font-size="9.5" font-weight="600" letter-spacing="2.8">06 / LIVE TELEMETRY</text>
  <text x="{w - 30}" y="29" text-anchor="end" fill="{IVORY_DIM}" font-family="{FONT_MONO}" font-size="10.5">{esc(cal.date_start)} — {esc(cal.date_end)}</text>

  <line x1="1" y1="43" x2="{w - 1}" y2="43" stroke="{BORDER}" stroke-width="1" />
  <g clip-path="url(#statsClip)">
    <rect x="-240" y="42.5" width="240" height="1.2" fill="url(#statsShimmer)">
      <animate attributeName="x" from="-240" to="1040" dur="8s" repeatCount="indefinite" />
    </rect>
  </g>

  {"".join(cols_svg)}
</svg>'''


def main() -> int:
    print(f"Fetching live GitHub calendar and repositories for @{USERNAME}...")
    cal = fetch_contributions(USERNAME)
    repos = fetch_repos(USERNAME)

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    outputs = {
        "header.svg": build_header_svg(),
        "panels.svg": build_panels_svg(repos),
        "city.svg": build_city_svg(cal),
        "fish.svg": build_fish_svg(cal),
        "stats.svg": build_stats_svg(cal),
    }

    for fname, content in outputs.items():
        validate_svg(content, fname)
        out_path = ASSETS_DIR / fname
        out_path.write_text(content, encoding="utf-8")

    print(f"Calendar span      : {cal.date_start} -> {cal.date_end} ({len(cal.days)} days)")
    print(f"Total contributions: {cal.total_contributions}")
    print(f"Active / Empty days: {cal.active_days} / {cal.empty_days}")
    print(f"Longest streak     : {cal.longest_streak} days ({cal.streak_start} -> {cal.streak_end})")
    print(f"Best day           : {cal.best_count} contributions on {cal.best_date}")
    print(f"Public repositories: {len(repos)}")
    print("Generated SVGs     : " + ", ".join(f"assets/{k}" for k in outputs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
