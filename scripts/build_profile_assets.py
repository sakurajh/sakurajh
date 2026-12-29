#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate dynamic, animated Sakura Aurora SVGs and sync README blog posts."""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
DATA_DIR = ROOT / "data"
CACHE_PATH = DATA_DIR / "profile_data.json"
CSDN_PATH = ROOT / "csdn.json"
README_PATH = ROOT / "README.md"

USERNAME = "sakurajh"
BLOG_RSS_URL = "https://www.sakura.work.gd/rss.xml"
BLOG_BASE_POST_COUNT = 109  # Historical archive since 2017

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

LANG_COLORS: Dict[str, str] = {
    "Python": "#38bdf8",
    "TypeScript": "#818cf8",
    "JavaScript": "#fbbf24",
    "HTML": "#fb7185",
    "CSS": "#c084fc",
    "C": "#34d399",
    "C++": "#2dd4bf",
    "C#": "#a78bfa",
    "Java": "#fb923c",
    "Rust": "#f97316",
    "SQL": "#60a5fa",
    "Shell": "#4ade80",
    "Vue": "#34d399",
}

FONT_SANS = (
    "'Inter', 'PingFang SC', 'Microsoft YaHei', 'Segoe UI', "
    "-apple-system, BlinkMacSystemFont, sans-serif"
)
FONT_MONO = (
    "'JetBrains Mono', 'Fira Code', 'Cascadia Code', ui-monospace, "
    "SFMono-Regular, Consolas, monospace"
)


def http_get_text(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 20) -> str:
    req_headers = {"User-Agent": UA}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def http_get_json(url: str, token: Optional[str] = None, timeout: int = 20) -> Any:
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return json.loads(http_get_text(url, headers=headers, timeout=timeout))


def load_cache() -> Dict[str, Any]:
    if CACHE_PATH.exists():
        try:
            return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def load_csdn() -> Dict[str, Any]:
    if CSDN_PATH.exists():
        try:
            return json.loads(CSDN_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"views": 55660, "original": 100, "fans": 409, "following": 123}


def fetch_github_core(token: Optional[str], fallback: Dict[str, Any]) -> Dict[str, Any]:
    result = dict(fallback)
    try:
        user = http_get_json(f"https://api.github.com/users/{USERNAME}", token=token)
        repos = http_get_json(
            f"https://api.github.com/users/{USERNAME}/repos?per_page=100&sort=updated",
            token=token,
        )
        own_repos = [r for r in repos if not r.get("fork")]
        total_stars = sum(int(r.get("stargazers_count") or 0) for r in repos)
        total_forks = sum(int(r.get("forks_count") or 0) for r in repos)

        # Balanced language weighting across original projects (exclude profile repo & upstream mirror)
        lang_scores: Dict[str, float] = {}
        excluded = {USERNAME.lower(), "sakuraremote"}
        for r in own_repos:
            name = (r.get("name") or "").lower()
            if name in excluded:
                continue
            lang = r.get("language")
            if not lang:
                continue
            if lang == "Jupyter Notebook":
                lang = "Python"
            elif lang == "TSQL":
                lang = "SQL"
            # Blend project count with log-scaled repo size so vendored assets never drown real stacks
            size_kb = max(1, int(r.get("size") or 1))
            weight = 1.0 + 0.18 * math.log10(min(size_kb, 50000) + 10)
            lang_scores[lang] = lang_scores.get(lang, 0.0) + weight

        # Also boost Python slightly for python-emotion-system (FastAPI backend tagged HTML by GitHub)
        if any((r.get("name") or "").lower() == "python-emotion-system" for r in own_repos):
            lang_scores["Python"] = lang_scores.get("Python", 0.0) + 1.15

        total_score = sum(lang_scores.values()) or 1.0
        sorted_langs = sorted(lang_scores.items(), key=lambda kv: kv[1], reverse=True)
        top_langs = [
            {
                "name": name,
                "pct": round(score * 100.0 / total_score, 1),
                "color": LANG_COLORS.get(name, "#a78bfa"),
            }
            for name, score in sorted_langs[:5]
        ]
        # Normalize rounding cleanly to display nicely
        if top_langs:
            other_pct = round(max(0.0, 100.0 - sum(x["pct"] for x in top_langs[:-1])), 1)
            if len(sorted_langs) <= 5:
                top_langs[-1]["pct"] = other_pct

        result.update(
            {
                "public_repos": int(user.get("public_repos") or 24),
                "followers": int(user.get("followers") or 1),
                "following": int(user.get("following") or 1),
                "stars": total_stars,
                "forks": total_forks,
                "top_langs": top_langs,
            }
        )
    except Exception as exc:
        print(f"[warn] GitHub REST fetch failed, using cache: {exc}", file=sys.stderr)
    return result


def fetch_github_contributions(fallback: Dict[str, Any]) -> Dict[str, Any]:
    """Parse GitHub's public contributions calendar HTML for exact 365-day & monthly counts."""
    result = dict(fallback)
    try:
        html = http_get_text(f"https://github.com/users/{USERNAME}/contributions")
        m_total = re.search(r"([\d,]+)\s+contributions?\s+in\s+the\s+last\s+year", html)
        total_year = int(m_total.group(1).replace(",", "")) if m_total else 0

        # Map element id -> YYYY-MM-DD
        id_to_date: Dict[str, str] = {}
        for m in re.finditer(
            r'data-date="(\d{4}-\d{2}-\d{2})"[^>]*id="([^"]+)"|'
            r'id="([^"]+)"[^>]*data-date="(\d{4}-\d{2}-\d{2})"',
            html,
        ):
            if m.group(1) and m.group(2):
                id_to_date[m.group(2)] = m.group(1)
            elif m.group(3) and m.group(4):
                id_to_date[m.group(3)] = m.group(4)

        daily: Dict[str, int] = {d: 0 for d in id_to_date.values()}
        for m in re.finditer(r'<tool-tip[^>]*for="([^"]+)"[^>]*>([^<]+)</tool-tip>', html):
            cid, text = m.group(1), m.group(2).strip()
            date_str = id_to_date.get(cid)
            if not date_str:
                continue
            mc = re.match(r"(\d+)\s+contribution", text)
            daily[date_str] = int(mc.group(1)) if mc else 0

        if daily:
            dates_sorted = sorted(daily.keys())
            active_days = sum(1 for v in daily.values() if v > 0)
            peak_day_count = max(daily.values()) if daily else 0

            # Compute current streak (up to today or yesterday) and longest streak in window
            longest = 0
            run = 0
            for d in dates_sorted:
                if daily[d] > 0:
                    run += 1
                    longest = max(longest, run)
                else:
                    run = 0

            # Current streak from the end (allow today == 0 if yesterday > 0)
            cur = 0
            idx = len(dates_sorted) - 1
            if idx >= 0 and daily[dates_sorted[idx]] == 0:
                idx -= 1
            while idx >= 0 and daily[dates_sorted[idx]] > 0:
                cur += 1
                idx -= 1

            # Build ordered last 12 months list
            monthly_map: Dict[str, int] = {}
            for d, cnt in daily.items():
                ym = d[:7]
                monthly_map[ym] = monthly_map.get(ym, 0) + cnt
            months_sorted = sorted(monthly_map.keys())[-12:]
            monthly_series = [{"month": ym, "label": ym[5:] + "月", "count": monthly_map[ym]} for ym in months_sorted]

            if total_year == 0:
                total_year = sum(daily.values())

            result.update(
                {
                    "contributions_year": total_year,
                    "active_days": active_days,
                    "peak_day_count": peak_day_count,
                    "current_streak": cur,
                    "longest_streak_year": longest,
                    "monthly_series": monthly_series,
                }
            )
    except Exception as exc:
        print(f"[warn] Contributions HTML fetch failed, using cache: {exc}", file=sys.stderr)
    return result


def fetch_blog_posts(fallback: List[Dict[str, str]]) -> List[Dict[str, str]]:
    try:
        raw = http_get_text(BLOG_RSS_URL, timeout=15)
        root = ET.fromstring(raw)
        posts: List[Dict[str, str]] = []
        for item in root.findall(".//item")[:4]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            date_str = ""
            if pub:
                try:
                    date_str = parsedate_to_datetime(pub).strftime("%Y-%m-%d")
                except Exception:
                    date_str = pub[:16]
            if title and link:
                posts.append({"title": title, "link": link, "date": date_str})
        if posts:
            return posts
    except Exception as exc:
        print(f"[warn] Blog RSS fetch failed, using cache: {exc}", file=sys.stderr)
    return fallback


def fmt_compact_num(n: int) -> str:
    if n >= 10000:
        return f"{n / 1000.0:.1f}k"
    if n >= 1000:
        return f"{n:,}"
    return str(n)


def measure_text_px(text: str, font_size: float = 12.0) -> float:
    """Estimate rendered width of mixed ASCII + CJK text accurately for pill sizing."""
    total = 0.0
    for ch in text:
        code = ord(ch)
        if code > 0x2E7F:  # CJK & fullwidth
            total += font_size * 1.02
        elif ch in "ilI1|.,:;'`! ":
            total += font_size * 0.38
        elif ch in "mwMW@":
            total += font_size * 0.84
        elif ch.isupper():
            total += font_size * 0.68
        else:
            total += font_size * 0.58
    return total


def theme_palette(mode: str) -> Dict[str, str]:
    if mode == "dark":
        return {
            "bg0": "#0b0f1a",
            "bg1": "#111729",
            "bg2": "#0d1322",
            "surface": "#131a2c",
            "surface_soft": "#161f35",
            "card_bg": "rgba(19, 26, 44, 0.78)",
            "card_solid": "#131b2e",
            "pill_bg": "#151e34",
            "border": "#26324d",
            "border_soft": "#1e2942",
            "ink": "#f1f5f9",
            "ink_sub": "#cbd5e1",
            "ink_muted": "#94a3b8",
            "ink_dim": "#64748b",
            "sakura": "#ff7eb6",
            "sakura_soft": "#fbcfe8",
            "violet": "#a78bfa",
            "indigo": "#6366f1",
            "cyan": "#38bdf8",
            "emerald": "#34d399",
            "coral": "#fb923c",
            "grid": "#334155",
            "track": "#1e293b",
            "term_bg": "#0c111e",
            "term_bar": "#131b2e",
            "code_kw": "#ff7eb6",
            "code_var": "#e2e8f0",
            "code_key": "#7dd3fc",
            "code_str": "#a5f3fc",
            "code_punct": "#64748b",
            "orb_opacity": "0.34",
            "petal_opacity": "0.78",
        }
    return {
        "bg0": "#fdfbff",
        "bg1": "#f6f3ff",
        "bg2": "#f0f9ff",
        "surface": "#ffffff",
        "surface_soft": "#f8fafc",
        "card_bg": "rgba(255, 255, 255, 0.86)",
        "card_solid": "#ffffff",
        "pill_bg": "#ffffff",
        "border": "#e2e8f0",
        "border_soft": "#e9edf5",
        "ink": "#0f172a",
        "ink_sub": "#334155",
        "ink_muted": "#475569",
        "ink_dim": "#64748b",
        "sakura": "#ec4899",
        "sakura_soft": "#f472b6",
        "violet": "#7c3aed",
        "indigo": "#4f46e5",
        "cyan": "#0284c7",
        "emerald": "#059669",
        "coral": "#ea580c",
        "grid": "#cbd5e1",
        "track": "#e2e8f0",
        "term_bg": "#ffffff",
        "term_bar": "#f8fafc",
        "code_kw": "#db2777",
        "code_var": "#0f172a",
        "code_key": "#4f46e5",
        "code_str": "#0284c7",
        "code_punct": "#94a3b8",
        "orb_opacity": "0.22",
        "petal_opacity": "0.62",
    }


def build_hero_svg(mode: str, data: Dict[str, Any]) -> str:
    p = theme_palette(mode)
    stars = data.get("stars", 16)
    public_repos = data.get("public_repos", 24)
    csdn_views_fmt = fmt_compact_num(int(data.get("csdn", {}).get("views", 55660)))

    # 14 delicately staggered falling sakura petals (negative delays => already in flight on load)
    petal_specs = [
        (75, 11.5, -2.1, 0.85, p["sakura"]),
        (165, 14.0, -7.4, 0.65, p["sakura_soft"]),
        (250, 10.8, -4.8, 0.95, p["sakura"]),
        (345, 15.2, -11.3, 0.72, p["violet"]),
        (430, 12.6, -1.5, 0.88, p["sakura_soft"]),
        (510, 13.8, -8.9, 0.62, p["sakura"]),
        (600, 11.2, -5.6, 0.80, p["sakura_soft"]),
        (690, 14.6, -12.1, 0.68, p["sakura"]),
        (780, 12.0, -3.7, 0.90, p["sakura_soft"]),
        (850, 13.4, -9.8, 0.75, p["sakura"]),
        (120, 16.0, -13.5, 0.58, p["sakura_soft"]),
        (395, 13.0, -6.2, 0.70, p["sakura"]),
        (645, 15.5, -10.4, 0.60, p["violet"]),
        (815, 10.5, -0.9, 0.78, p["sakura"]),
    ]
    petal_nodes = []
    for idx, (px, dur, delay, scale, color) in enumerate(petal_specs):
        cls = "petal-a" if idx % 2 == 0 else "petal-b"
        petal_nodes.append(
            f'<g transform="translate({px}, -18)">'
            f'<g class="{cls}" style="animation-duration:{dur}s;animation-delay:{delay}s;">'
            f'<use href="#petal-{mode}" fill="{color}" opacity="{p["petal_opacity"]}" '
            f'transform="scale({scale})"/>'
            f"</g></g>"
        )
    petals_svg = "\n      ".join(petal_nodes)

    # Bottom audio/signal equalizer bars inside the floating right-side code card
    eq_bars = []
    eq_heights = [6, 11, 8, 14, 10, 16, 9, 13, 15, 7, 12, 16, 10, 8, 14, 11, 15, 9, 13, 7, 12, 10, 14, 8]
    for i, h in enumerate(eq_heights):
        bx = 524 + i * 13
        dur = 1.4 + (i % 5) * 0.28
        delay = -((i * 0.17) % 1.8)
        eq_bars.append(
            f'<rect x="{bx}" y="{274 - h}" width="5" height="{h}" rx="2.5" '
            f'fill="url(#eq-grad-{mode})" class="eq-bar" '
            f'style="transform-origin:{bx + 2.5}px 274px;animation-duration:{dur:.2f}s;animation-delay:{delay:.2f}s;"/>'
        )
    eq_svg = "\n      ".join(eq_bars)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="316" viewBox="0 0 900 316" fill="none">
  <defs>
    <clipPath id="hero-clip-{mode}">
      <rect x="1" y="1" width="898" height="314" rx="18"/>
    </clipPath>
    <linearGradient id="bg-grad-{mode}" x1="0" y1="0" x2="900" y2="316" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['bg0']}"/>
      <stop offset="52%" stop-color="{p['bg1']}"/>
      <stop offset="100%" stop-color="{p['bg2']}"/>
    </linearGradient>
    <linearGradient id="title-grad-{mode}" x1="40" y1="75" x2="310" y2="128" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['sakura']}">
        <animate attributeName="stop-color" values="{p['sakura']};{p['violet']};{p['cyan']};{p['sakura']}" dur="8s" repeatCount="indefinite"/>
      </stop>
      <stop offset="50%" stop-color="{p['violet']}">
        <animate attributeName="stop-color" values="{p['violet']};{p['cyan']};{p['sakura']};{p['violet']}" dur="8s" repeatCount="indefinite"/>
      </stop>
      <stop offset="100%" stop-color="{p['cyan']}">
        <animate attributeName="stop-color" values="{p['cyan']};{p['sakura']};{p['violet']};{p['cyan']}" dur="8s" repeatCount="indefinite"/>
      </stop>
    </linearGradient>
    <linearGradient id="border-beam-{mode}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{p['sakura']}" stop-opacity="0"/>
      <stop offset="35%" stop-color="{p['sakura']}" stop-opacity="0.95"/>
      <stop offset="65%" stop-color="{p['cyan']}" stop-opacity="0.95"/>
      <stop offset="100%" stop-color="{p['cyan']}" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="eq-grad-{mode}" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="{p['sakura']}"/>
      <stop offset="100%" stop-color="{p['cyan']}"/>
    </linearGradient>
    <radialGradient id="orb-pink-{mode}" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{p['sakura']}" stop-opacity="0.9"/>
      <stop offset="100%" stop-color="{p['sakura']}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="orb-violet-{mode}" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{p['indigo']}" stop-opacity="0.9"/>
      <stop offset="100%" stop-color="{p['indigo']}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="orb-cyan-{mode}" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{p['cyan']}" stop-opacity="0.85"/>
      <stop offset="100%" stop-color="{p['cyan']}" stop-opacity="0"/>
    </radialGradient>
    <pattern id="dot-grid-{mode}" width="26" height="26" patternUnits="userSpaceOnUse">
      <circle cx="2" cy="2" r="1" fill="{p['grid']}" opacity="0.34"/>
    </pattern>
    <path id="petal-{mode}" d="M0,-7 C4.2,-6.5 6.8,-1.8 4.8,3.6 C3.2,6.8 1.2,7.6 0,5.2 C-1.2,7.6 -3.2,6.8 -4.8,3.6 C-6.8,-1.8 -4.2,-6.5 0,-7 Z"/>
  </defs>

  <style><![CDATA[
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes orbDriftA {{
      0%, 100% {{ transform: translate(0px, 0px) scale(1); }}
      50% {{ transform: translate(42px, 24px) scale(1.08); }}
    }}
    @keyframes orbDriftB {{
      0%, 100% {{ transform: translate(0px, 0px) scale(1); }}
      50% {{ transform: translate(-38px, -22px) scale(1.1); }}
    }}
    @keyframes orbDriftC {{
      0%, 100% {{ transform: translate(0px, 0px) scale(1); }}
      50% {{ transform: translate(26px, -30px) scale(0.94); }}
    }}
    @keyframes petalFallA {{
      0% {{ transform: translate(0px, 0px) rotate(0deg); opacity: 0; }}
      10% {{ opacity: 1; }}
      50% {{ transform: translate(-48px, 180px) rotate(165deg); }}
      88% {{ opacity: 0.9; }}
      100% {{ transform: translate(-96px, 355px) rotate(330deg); opacity: 0; }}
    }}
    @keyframes petalFallB {{
      0% {{ transform: translate(0px, 0px) rotate(20deg); opacity: 0; }}
      12% {{ opacity: 1; }}
      52% {{ transform: translate(-64px, 185px) rotate(-145deg); }}
      88% {{ opacity: 0.85; }}
      100% {{ transform: translate(-120px, 355px) rotate(-310deg); opacity: 0; }}
    }}
    @keyframes floatCard {{
      0%, 100% {{ transform: translateY(0px); }}
      50% {{ transform: translateY(-4px); }}
    }}
    @keyframes pingRing {{
      0% {{ transform: scale(0.8); opacity: 0.85; }}
      80%, 100% {{ transform: scale(2.4); opacity: 0; }}
    }}
    @keyframes caretBlink {{
      0%, 49% {{ opacity: 1; }}
      50%, 100% {{ opacity: 0.12; }}
    }}
    @keyframes cycle1 {{
      0%, 28% {{ opacity: 1; transform: translateY(0px); }}
      33%, 95% {{ opacity: 0; transform: translateY(-6px); }}
      96% {{ opacity: 0; transform: translateY(6px); }}
      100% {{ opacity: 1; transform: translateY(0px); }}
    }}
    @keyframes cycle2 {{
      0%, 30% {{ opacity: 0; transform: translateY(6px); }}
      35%, 62% {{ opacity: 1; transform: translateY(0px); }}
      67%, 100% {{ opacity: 0; transform: translateY(-6px); }}
    }}
    @keyframes cycle3 {{
      0%, 64% {{ opacity: 0; transform: translateY(6px); }}
      69%, 94% {{ opacity: 1; transform: translateY(0px); }}
      99%, 100% {{ opacity: 0; transform: translateY(-6px); }}
    }}
    @keyframes eqPulse {{
      0%, 100% {{ transform: scaleY(0.35); opacity: 0.55; }}
      50% {{ transform: scaleY(1); opacity: 0.95; }}
    }}
    @keyframes borderTrace {{
      0% {{ stroke-dashoffset: 2420; }}
      100% {{ stroke-dashoffset: 0; }}
    }}
    .orb-a {{ animation: orbDriftA 16s ease-in-out infinite; }}
    .orb-b {{ animation: orbDriftB 20s ease-in-out infinite; }}
    .orb-c {{ animation: orbDriftC 18s ease-in-out infinite; }}
    .petal-a {{ animation: petalFallA 12s linear infinite; }}
    .petal-b {{ animation: petalFallB 14s linear infinite; }}
    .float-card {{ animation: floatCard 6s ease-in-out infinite; }}
    .ping-ring {{ transform-origin: 55px 46px; animation: pingRing 2.2s cubic-bezier(0,0,0.2,1) infinite; }}
    .caret {{ animation: caretBlink 1.1s step-end infinite; }}
    .line-1 {{ animation: cycle1 12s ease-in-out infinite; }}
    .line-2 {{ animation: cycle2 12s ease-in-out infinite; }}
    .line-3 {{ animation: cycle3 12s ease-in-out infinite; }}
    .eq-bar {{ animation: eqPulse 1.8s ease-in-out infinite; }}
    .border-trace {{ stroke-dasharray: 240 2180; animation: borderTrace 9s linear infinite; }}
  ]]></style>

  <!-- Clipped Canvas -->
  <g clip-path="url(#hero-clip-{mode})">
    <rect x="0" y="0" width="900" height="316" fill="url(#bg-grad-{mode})"/>
    <rect x="0" y="0" width="900" height="316" fill="url(#dot-grid-{mode})"/>

    <!-- Ambient Drifting Aurora Orbs -->
    <g opacity="{p['orb_opacity']}">
      <circle class="orb-a" cx="170" cy="70" r="190" fill="url(#orb-pink-{mode})"/>
      <circle class="orb-b" cx="760" cy="245" r="210" fill="url(#orb-cyan-{mode})"/>
      <circle class="orb-c" cx="480" cy="170" r="180" fill="url(#orb-violet-{mode})"/>
    </g>

    <!-- Subtle Decorative Orbit Ring -->
    <circle cx="710" cy="158" r="210" stroke="{p['border']}" stroke-width="1" stroke-dasharray="4 6" opacity="0.45"/>

    <!-- Falling Sakura Petals -->
    <g>
      {petals_svg}
    </g>

    <!-- LEFT COLUMN: Identity -->
    <!-- Online Status Pill -->
    <rect x="40" y="33" width="292" height="26" rx="13" fill="{p['pill_bg']}" stroke="{p['border']}" stroke-width="1"/>
    <circle class="ping-ring" cx="55" cy="46" r="4" fill="{p['emerald']}"/>
    <circle cx="55" cy="46" r="3.6" fill="{p['emerald']}"/>
    <text x="69" y="50" class="mono" font-size="10.5" font-weight="600" letter-spacing="0.7" fill="{p['ink_muted']}">ONLINE · XI'AN UTC+8 · BUILDING</text>

    <!-- Main Wordmark + CN Name Pill -->
    <text x="40" y="124" class="sans" font-size="54" font-weight="800" letter-spacing="-1.5" fill="url(#title-grad-{mode})">sakurajh</text>
    <rect x="292" y="92" width="58" height="26" rx="13" fill="{p['pill_bg']}" stroke="{p['sakura']}" stroke-opacity="0.55" stroke-width="1"/>
    <text x="321" y="109" text-anchor="middle" class="sans" font-size="12.5" font-weight="700" fill="{p['sakura']}">小赵</text>

    <!-- Role Subtitle -->
    <text x="42" y="156" class="sans" font-size="14" font-weight="500" fill="{p['ink_sub']}">科学计算工具 · 3D 数字孪生 · AI 全栈 · 嵌入式硬件</text>

    <!-- Animated Cycling Terminal Capsule -->
    <rect x="40" y="178" width="440" height="44" rx="11" fill="{p['term_bg']}" stroke="{p['border']}" stroke-width="1"/>
    <text x="56" y="205" class="mono" font-size="14" font-weight="700" fill="{p['sakura']}">❯</text>
    <g class="line-1">
      <text x="76" y="204.5" class="sans" font-size="13" font-weight="500" fill="{p['ink']}">把重复劳动变成一键脚本 · Automate Everything</text>
    </g>
    <g class="line-2">
      <text x="76" y="204.5" class="sans" font-size="13" font-weight="500" fill="{p['ink']}">从 STM32 电路板到 Three.js 3D 数字孪生</text>
    </g>
    <g class="line-3">
      <text x="76" y="204.5" class="sans" font-size="13" font-weight="500" fill="{p['ink']}">不必仰望别人，自己亦是风景 · Keep Curious</text>
    </g>
    <rect class="caret" x="458" y="193" width="7" height="14" rx="1.5" fill="{p['cyan']}"/>

    <!-- Bottom Mini Live Metric Chips -->
    <g transform="translate(40, 242)">
      <rect x="0" y="0" width="136" height="32" rx="9" fill="{p['pill_bg']}" stroke="{p['border']}" stroke-width="1"/>
      <circle cx="15" cy="16" r="3.5" fill="{p['sakura']}"/>
      <text x="27" y="20" class="mono" font-size="11.5" font-weight="600" fill="{p['ink_sub']}">{public_repos} Public Repos</text>

      <rect x="148" y="0" width="128" height="32" rx="9" fill="{p['pill_bg']}" stroke="{p['border']}" stroke-width="1"/>
      <circle cx="163" cy="16" r="3.5" fill="{p['violet']}"/>
      <text x="175" y="20" class="mono" font-size="11.5" font-weight="600" fill="{p['ink_sub']}">★ {stars} Stars</text>

      <rect x="288" y="0" width="152" height="32" rx="9" fill="{p['pill_bg']}" stroke="{p['border']}" stroke-width="1"/>
      <circle cx="303" cy="16" r="3.5" fill="{p['cyan']}"/>
      <text x="315" y="20" class="mono" font-size="11.5" font-weight="600" fill="{p['ink_sub']}">CSDN {csdn_views_fmt}+</text>
    </g>

    <!-- RIGHT COLUMN: Floating Glass Code Terminal -->
    <g class="float-card">
      <rect x="504" y="28" width="356" height="260" rx="14" fill="{p['term_bg']}" stroke="{p['border']}" stroke-width="1"/>
      <path d="M518,28 H846 A14,14 0 0 1 860,42 V62 H504 V42 A14,14 0 0 1 518,28 Z" fill="{p['term_bar']}"/>
      <line x1="504" y1="62" x2="860" y2="62" stroke="{p['border_soft']}" stroke-width="1"/>
      <circle cx="523" cy="45" r="4.5" fill="#ff5f56"/>
      <circle cx="538" cy="45" r="4.5" fill="#ffbd2e"/>
      <circle cx="553" cy="45" r="4.5" fill="#27c93f"/>
      <text x="570" y="49" class="mono" font-size="11" fill="{p['ink_dim']}">~/sakura.config.ts</text>
      <rect x="802" y="36" width="44" height="18" rx="9" fill="{p['sakura']}" fill-opacity="0.14"/>
      <text x="824" y="48.5" text-anchor="middle" class="mono" font-size="9.5" font-weight="700" fill="{p['sakura']}">LIVE</text>

      <!-- Syntax Highlighted Profile Code -->
      <g class="mono" font-size="11.8">
        <text x="522" y="88"><tspan fill="{p['code_kw']}">const</tspan><tspan fill="{p['code_var']}"> sakurajh </tspan><tspan fill="{p['code_punct']}">= {{</tspan></text>
        <text x="538" y="110"><tspan fill="{p['code_key']}">alias</tspan><tspan fill="{p['code_punct']}">: </tspan><tspan fill="{p['code_str']}">"小赵 · Sakura"</tspan><tspan fill="{p['code_punct']}">,</tspan></text>
        <text x="538" y="132"><tspan fill="{p['code_key']}">craft</tspan><tspan fill="{p['code_punct']}">: [</tspan><tspan fill="{p['code_str']}">"HPC"</tspan><tspan fill="{p['code_punct']}">, </tspan><tspan fill="{p['code_str']}">"3D Web"</tspan><tspan fill="{p['code_punct']}">, </tspan><tspan fill="{p['code_str']}">"AI"</tspan><tspan fill="{p['code_punct']}">, </tspan><tspan fill="{p['code_str']}">"MCU"</tspan><tspan fill="{p['code_punct']}">],</tspan></text>
        <text x="538" y="154"><tspan fill="{p['code_key']}">stack</tspan><tspan fill="{p['code_punct']}">: [</tspan><tspan fill="{p['code_str']}">"Python"</tspan><tspan fill="{p['code_punct']}">, </tspan><tspan fill="{p['code_str']}">"TS"</tspan><tspan fill="{p['code_punct']}">, </tspan><tspan fill="{p['code_str']}">"Three.js"</tspan><tspan fill="{p['code_punct']}">, </tspan><tspan fill="{p['code_str']}">"C"</tspan><tspan fill="{p['code_punct']}">],</tspan></text>
        <text x="538" y="176"><tspan fill="{p['code_key']}">portal</tspan><tspan fill="{p['code_punct']}">: </tspan><tspan fill="{p['code_str']}">"sakurajh.xyz"</tspan><tspan fill="{p['code_punct']}">,</tspan></text>
        <text x="538" y="198"><tspan fill="{p['code_key']}">blog</tspan><tspan fill="{p['code_punct']}">:   </tspan><tspan fill="{p['code_str']}">"sakura.work.gd"</tspan><tspan fill="{p['code_punct']}">,</tspan></text>
        <text x="538" y="220"><tspan fill="{p['code_key']}">motto</tspan><tspan fill="{p['code_punct']}">:  </tspan><tspan fill="{p['code_str']}">"Keep Coding · Keep Curious"</tspan></text>
        <text x="522" y="242"><tspan fill="{p['code_punct']}">}};</tspan></text>
      </g>

      <!-- Live Signal Equalizer -->
      <line x1="522" y1="252" x2="842" y2="252" stroke="{p['border_soft']}" stroke-width="1"/>
      {eq_svg}
    </g>
  </g>

  <!-- Crisp Static Border + Animated Travelling Glow Border -->
  <rect x="1" y="1" width="898" height="314" rx="18" stroke="{p['border']}" stroke-width="1.2"/>
  <rect class="border-trace" x="1" y="1" width="898" height="314" rx="18" stroke="url(#border-beam-{mode})" stroke-width="1.6"/>
</svg>
'''


def build_divider_svg(mode: str) -> str:
    p = theme_palette(mode)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="28" viewBox="0 0 900 28" fill="none">
  <defs>
    <linearGradient id="div-line-{mode}" x1="20" y1="14" x2="880" y2="14" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['border']}" stop-opacity="0"/>
      <stop offset="20%" stop-color="{p['border']}" stop-opacity="0.85"/>
      <stop offset="50%" stop-color="{p['sakura']}" stop-opacity="0.7"/>
      <stop offset="80%" stop-color="{p['border']}" stop-opacity="0.85"/>
      <stop offset="100%" stop-color="{p['border']}" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="div-beam-{mode}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{p['sakura']}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{p['cyan']}" stop-opacity="1"/>
      <stop offset="100%" stop-color="{p['sakura']}" stop-opacity="0"/>
    </linearGradient>
    <clipPath id="div-clip-{mode}">
      <rect x="20" y="11" width="860" height="6"/>
    </clipPath>
  </defs>
  <style><![CDATA[
    @keyframes scanBeam {{
      0% {{ transform: translateX(-180px); }}
      100% {{ transform: translateX(920px); }}
    }}
    @keyframes slowSpin {{
      0% {{ transform: rotate(0deg); }}
      100% {{ transform: rotate(360deg); }}
    }}
    .scan-beam {{ animation: scanBeam 4.4s cubic-bezier(0.4, 0, 0.2, 1) infinite; }}
    .sakura-spin {{ transform-origin: 450px 14px; animation: slowSpin 18s linear infinite; }}
  ]]></style>
  <line x1="20" y1="14" x2="880" y2="14" stroke="url(#div-line-{mode})" stroke-width="1.2"/>
  <g clip-path="url(#div-clip-{mode})">
    <rect class="scan-beam" x="0" y="13" width="180" height="2" rx="1" fill="url(#div-beam-{mode})"/>
  </g>
  <!-- Centered 5-petal Sakura Emblem -->
  <circle cx="450" cy="14" r="11" fill="{p['bg0']}" stroke="{p['border']}" stroke-width="1"/>
  <g class="sakura-spin">
    <path d="M450,7.5 C451.8,8 452.5,10.5 450,13 C447.5,10.5 448.2,8 450,7.5 Z" fill="{p['sakura']}"/>
    <path d="M450,7.5 C451.8,8 452.5,10.5 450,13 C447.5,10.5 448.2,8 450,7.5 Z" fill="{p['sakura']}" transform="rotate(72 450 14)"/>
    <path d="M450,7.5 C451.8,8 452.5,10.5 450,13 C447.5,10.5 448.2,8 450,7.5 Z" fill="{p['sakura']}" transform="rotate(144 450 14)"/>
    <path d="M450,7.5 C451.8,8 452.5,10.5 450,13 C447.5,10.5 448.2,8 450,7.5 Z" fill="{p['sakura']}" transform="rotate(216 450 14)"/>
    <path d="M450,7.5 C451.8,8 452.5,10.5 450,13 C447.5,10.5 448.2,8 450,7.5 Z" fill="{p['sakura']}" transform="rotate(288 450 14)"/>
    <circle cx="450" cy="14" r="1.6" fill="{p['cyan']}"/>
  </g>
</svg>
'''


def build_stack_svg(mode: str) -> str:
    p = theme_palette(mode)

    row1 = [
        ("Python", "#38bdf8"),
        ("FastAPI", "#10b981"),
        ("TypeScript", "#6366f1"),
        ("Three.js 3D", "#ff7eb6"),
        ("JavaScript", "#fbbf24"),
        ("Electron", "#22d3ee"),
        ("OpenCV", "#f43f5e"),
        ("GROMACS · HPC", "#a78bfa"),
        ("Supabase", "#34d399"),
        ("Vercel", "#94a3b8"),
    ]
    row2 = [
        ("HarmonyOS ArkTS", "#0ea5e9"),
        ("C / STM32", "#34d399"),
        ("OpenMV Vision", "#fb7185"),
        ("EasyEDA PCB", "#60a5fa"),
        ("Java · SpringBoot", "#fb923c"),
        ("C# · .NET", "#a78bfa"),
        ("MySQL", "#38bdf8"),
        ("Linux · WSL2", "#facc15"),
        ("GitHub Actions", "#818cf8"),
        ("Rust", "#f97316"),
    ]

    def build_strip(items: List[Tuple[str, str]], y: int) -> Tuple[str, float]:
        x = 0.0
        gap = 12.0
        parts: List[str] = []
        for label, color in items:
            w = round(max(86.0, measure_text_px(label, 12.2) + 42.0), 1)
            parts.append(
                f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="34" rx="17" '
                f'fill="{p["pill_bg"]}" stroke="{p["border"]}" stroke-width="1"/>'
                f'<circle cx="{x + 16:.1f}" cy="{y + 17}" r="4" fill="{color}"/>'
                f'<text x="{x + 28:.1f}" y="{y + 21.2}" class="sans" font-size="12.2" '
                f'font-weight="600" fill="{p["ink_sub"]}">{escape(label)}</text>'
            )
            x += w + gap
        return "\n      ".join(parts), round(x, 1)

    strip1_svg, w1 = build_strip(row1, 50)
    strip2_svg, w2 = build_strip(row2, 98)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="154" viewBox="0 0 900 154" fill="none">
  <defs>
    <clipPath id="stack-clip-{mode}">
      <rect x="2" y="42" width="896" height="104" rx="12"/>
    </clipPath>
    <linearGradient id="stack-bg-{mode}" x1="0" y1="0" x2="900" y2="154" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['bg0']}"/>
      <stop offset="100%" stop-color="{p['bg1']}"/>
    </linearGradient>
    <linearGradient id="fade-l-{mode}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{p['bg0']}" stop-opacity="1"/>
      <stop offset="100%" stop-color="{p['bg0']}" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="fade-r-{mode}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{p['bg1']}" stop-opacity="0"/>
      <stop offset="100%" stop-color="{p['bg1']}" stop-opacity="1"/>
    </linearGradient>
  </defs>
  <style><![CDATA[
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes marqueeLeft {{
      0% {{ transform: translateX(0px); }}
      100% {{ transform: translateX(-{w1:.1f}px); }}
    }}
    @keyframes marqueeRight {{
      0% {{ transform: translateX(-{w2:.1f}px); }}
      100% {{ transform: translateX(0px); }}
    }}
    @keyframes dotPulse {{
      0%, 100% {{ opacity: 0.45; }}
      50% {{ opacity: 1; }}
    }}
    .track-1 {{ animation: marqueeLeft 30s linear infinite; }}
    .track-2 {{ animation: marqueeRight 34s linear infinite; }}
    .dot-pulse {{ animation: dotPulse 2.4s ease-in-out infinite; }}
  ]]></style>

  <rect x="1" y="1" width="898" height="152" rx="16" fill="url(#stack-bg-{mode})" stroke="{p['border']}" stroke-width="1.2"/>

  <!-- Header -->
  <circle class="dot-pulse" cx="24" cy="24" r="3.5" fill="{p['sakura']}"/>
  <text x="36" y="28" class="mono" font-size="11.5" font-weight="700" letter-spacing="0.9" fill="{p['sakura']}">TECH ARSENAL</text>
  <text x="148" y="28" class="sans" font-size="12" font-weight="500" fill="{p['ink_muted']}">核心技术栈与工程工具链</text>
  <text x="876" y="28" text-anchor="end" class="mono" font-size="10.5" letter-spacing="0.6" fill="{p['ink_dim']}">FULL-STACK · 3D · HPC · EMBEDDED</text>

  <!-- Dual Infinite Marquee Tracks -->
  <g clip-path="url(#stack-clip-{mode})">
    <g class="track-1">
      <g>{strip1_svg}</g>
      <g transform="translate({w1:.1f}, 0)">{strip1_svg}</g>
    </g>
    <g class="track-2">
      <g>{strip2_svg}</g>
      <g transform="translate({w2:.1f}, 0)">{strip2_svg}</g>
    </g>
    <!-- Smooth Edge Fade Masks -->
    <rect x="2" y="42" width="76" height="104" fill="url(#fade-l-{mode})"/>
    <rect x="822" y="42" width="76" height="104" fill="url(#fade-r-{mode})"/>
  </g>
</svg>
'''


def build_smooth_path(points: List[Tuple[float, float]], y_max: float) -> str:
    """Build a smooth cubic Bezier curve clamped to never dip below baseline y_max."""
    if not points:
        return ""
    if len(points) == 1:
        return f"M{points[0][0]:.1f},{points[0][1]:.1f}"
    cmds = [f"M{points[0][0]:.1f},{points[0][1]:.1f}"]
    n = len(points)
    for i in range(n - 1):
        p0 = points[i - 1] if i > 0 else points[i]
        p1 = points[i]
        p2 = points[i + 1]
        p3 = points[i + 2] if i + 2 < n else points[i + 1]
        c1x = p1[0] + (p2[0] - p0[0]) / 6.0
        c1y = p1[1] + (p2[1] - p0[1]) / 6.0
        c2x = p2[0] - (p3[0] - p1[0]) / 6.0
        c2y = p2[1] - (p3[1] - p1[1]) / 6.0
        # Clamp control y to prevent ugly overshoot below x-axis or above chart ceiling
        lo = min(p1[1], p2[1])
        hi = min(y_max, max(p1[1], p2[1]))
        c1y = max(lo, min(hi, c1y))
        c2y = max(lo, min(hi, c2y))
        cmds.append(f"C{c1x:.1f},{c1y:.1f} {c2x:.1f},{c2y:.1f} {p2[0]:.1f},{p2[1]:.1f}")
    return " ".join(cmds)


def build_telemetry_svg(mode: str, data: Dict[str, Any]) -> str:
    p = theme_palette(mode)
    public_repos = int(data.get("public_repos", 24))
    stars = int(data.get("stars", 16))
    followers = int(data.get("followers", 1))
    contribs_year = int(data.get("contributions_year", 110))
    active_days = int(data.get("active_days", 13))
    peak_day = int(data.get("peak_day_count", 23))
    csdn = data.get("csdn", {})
    csdn_views = int(csdn.get("views", 55660))
    csdn_original = int(csdn.get("original", 100))
    csdn_fans = int(csdn.get("fans", 409))
    updated_date = data.get("updated_date", dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d"))

    # 4 Top KPI Cards
    kpis = [
        ("GITHUB 开源仓库", f"{public_repos}", f"累计获赞 {stars} ★ · {followers} 关注", p["sakura"]),
        ("近一年提交活跃", f"{contribs_year}", f"活跃 {active_days} 天 · 单日峰值 {peak_day}", p["violet"]),
        ("CSDN 技术专栏", fmt_compact_num(csdn_views), f"{csdn_original} 篇原创 · {csdn_fans} 位粉丝", p["coral"]),
        ("独立实战博客", f"{BLOG_BASE_POST_COUNT}+", "sakura.work.gd · 持续更新", p["cyan"]),
    ]
    kpi_nodes = []
    for idx, (label, value, sub, accent) in enumerate(kpis):
        x = 24 + idx * (204 + 12)
        delay = idx * 0.65
        kpi_nodes.append(
            f'<g transform="translate({x}, 50)">'
            f'<rect x="0" y="0" width="204" height="76" rx="12" fill="{p["card_solid"]}" stroke="{p["border"]}" stroke-width="1"/>'
            f'<rect x="14" y="0" width="54" height="2.4" rx="1.2" fill="{accent}"/>'
            f'<circle cx="188" cy="18" r="3" fill="{accent}" class="kpi-dot" style="animation-delay:{delay:.2f}s;"/>'
            f'<text x="16" y="23" class="sans" font-size="11" font-weight="600" fill="{p["ink_muted"]}">{escape(label)}</text>'
            f'<text x="16" y="51" class="mono" font-size="24" font-weight="800" fill="{p["ink"]}">{escape(value)}</text>'
            f'<text x="16" y="67" class="sans" font-size="10.5" fill="{p["ink_dim"]}">{escape(sub)}</text>'
            f"</g>"
        )
    kpis_svg = "\n  ".join(kpi_nodes)

    # Bottom-Left: Top 5 Languages with full-width normalized bars + continuous sheen
    top_langs = data.get("top_langs") or [
        {"name": "Python", "pct": 31.2, "color": "#38bdf8"},
        {"name": "HTML", "pct": 21.8, "color": "#fb7185"},
        {"name": "TypeScript", "pct": 18.4, "color": "#818cf8"},
        {"name": "JavaScript", "pct": 16.6, "color": "#fbbf24"},
        {"name": "C", "pct": 12.0, "color": "#34d399"},
    ]
    max_pct = max((float(x.get("pct", 10.0)) for x in top_langs[:5]), default=30.0) or 30.0
    lang_nodes = []
    bar_x = 148
    bar_max_w = 224
    for idx, item in enumerate(top_langs[:5]):
        y = 180 + idx * 23
        pct = max(2.0, min(100.0, float(item.get("pct", 10.0))))
        # Normalize bar visually so leading language spans ~86% of track while showing exact %
        w = max(14.0, round(bar_max_w * min(0.92, (pct / max_pct) * 0.86), 1))
        col = item.get("color") or p["sakura"]
        raw_name = item.get("name", "Code")
        display_name = "HTML / 3D" if raw_name == "HTML" else raw_name
        lang_nodes.append(
            f'<circle cx="46" cy="{y - 4}" r="4" fill="{col}"/>'
            f'<text x="58" y="{y}" class="sans" font-size="11.8" font-weight="600" fill="{p["ink_sub"]}">{escape(display_name)}</text>'
            f'<rect x="{bar_x}" y="{y - 8}" width="{bar_max_w}" height="8" rx="4" fill="{p["track"]}"/>'
            f'<rect x="{bar_x}" y="{y - 8}" width="{w:.1f}" height="8" rx="4" fill="{col}" opacity="0.92"/>'
            f'<rect x="{bar_x}" y="{y - 8}" width="{w:.1f}" height="8" rx="4" fill="url(#bar-sheen-{mode})" opacity="0.7"/>'
            f'<text x="424" y="{y}" text-anchor="end" class="mono" font-size="11.2" font-weight="600" fill="{p["ink_muted"]}">{pct:.1f}%</text>'
        )
    langs_svg = "\n    ".join(lang_nodes)

    # Bottom-Right: 12-Month Activity Wave with travelling neon orb along exact Bezier path
    series = data.get("monthly_series") or [
        {"month": "2026-01", "label": "01月", "count": 23},
        {"month": "2026-02", "label": "02月", "count": 0},
        {"month": "2026-03", "label": "03月", "count": 0},
        {"month": "2026-04", "label": "04月", "count": 0},
        {"month": "2026-05", "label": "05月", "count": 12},
        {"month": "2026-06", "label": "06月", "count": 0},
        {"month": "2026-07", "label": "07月", "count": 0},
        {"month": "2026-08", "label": "08月", "count": 0},
        {"month": "2026-09", "label": "09月", "count": 0},
        {"month": "2026-10", "label": "10月", "count": 35},
        {"month": "2026-11", "label": "11月", "count": 18},
        {"month": "2026-12", "label": "12月", "count": 22},
    ]
    series = series[-12:]
    max_val = max((int(m.get("count", 0)) for m in series), default=1) or 1
    peak_entry = max(series, key=lambda m: int(m.get("count", 0)))
    peak_label = f"Peak {peak_entry['month'][5:]}月 · {peak_entry['count']}"

    gx0, gx1 = 480.0, 852.0
    gy_top, gy_bot = 186.0, 260.0
    step_x = (gx1 - gx0) / max(1, len(series) - 1)
    pts: List[Tuple[float, float]] = []
    for i, m in enumerate(series):
        px = gx0 + i * step_x
        val = int(m.get("count", 0))
        # Subtle sqrt compression so mid-size active months stay visually readable next to spikes
        norm = math.sqrt(val / max_val) if val > 0 else 0.0
        py = gy_bot - norm * (gy_bot - gy_top)
        pts.append((px, py))

    curve_d = build_smooth_path(pts, gy_bot)
    area_d = f"{curve_d} L{pts[-1][0]:.1f},{gy_bot:.1f} L{pts[0][0]:.1f},{gy_bot:.1f} Z"

    # Active dots + evenly spaced x-axis ticks for all 12 months
    wave_nodes = []
    for i, ((px, py), m) in enumerate(zip(pts, series)):
        cnt = int(m.get("count", 0))
        if cnt > 0:
            wave_nodes.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.4" fill="{p["card_solid"]}" '
                f'stroke="{p["sakura"]}" stroke-width="2"/>'
            )
        wave_nodes.append(
            f'<text x="{px:.1f}" y="279" text-anchor="middle" class="mono" font-size="9.2" '
            f'fill="{p["ink_dim"]}">{escape(m["month"][5:])}</text>'
        )
    wave_markers_svg = "\n    ".join(wave_nodes)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="314" viewBox="0 0 900 314" fill="none">
  <defs>
    <linearGradient id="tel-bg-{mode}" x1="0" y1="0" x2="900" y2="314" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['bg0']}"/>
      <stop offset="100%" stop-color="{p['bg1']}"/>
    </linearGradient>
    <linearGradient id="bar-sheen-{mode}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#ffffff" stop-opacity="0"/>
      <stop offset="45%" stop-color="#ffffff" stop-opacity="0.38">
        <animate attributeName="offset" values="-0.3;1.1" dur="3.4s" repeatCount="indefinite"/>
      </stop>
      <stop offset="100%" stop-color="#ffffff" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="wave-stroke-{mode}" x1="480" y1="0" x2="852" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['cyan']}"/>
      <stop offset="50%" stop-color="{p['violet']}"/>
      <stop offset="100%" stop-color="{p['sakura']}"/>
    </linearGradient>
    <linearGradient id="wave-fill-{mode}" x1="0" y1="186" x2="0" y2="262" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['sakura']}" stop-opacity="0.34"/>
      <stop offset="65%" stop-color="{p['indigo']}" stop-opacity="0.10"/>
      <stop offset="100%" stop-color="{p['cyan']}" stop-opacity="0.0"/>
    </linearGradient>
    <radialGradient id="orb-glow-{mode}" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{p['sakura']}" stop-opacity="0.95"/>
      <stop offset="100%" stop-color="{p['sakura']}" stop-opacity="0"/>
    </radialGradient>
    <path id="activity-curve-{mode}" d="{curve_d}"/>
  </defs>
  <style><![CDATA[
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes kpiBlink {{
      0%, 100% {{ opacity: 0.35; }}
      50% {{ opacity: 1; }}
    }}
    @keyframes waveFlow {{
      0% {{ stroke-dashoffset: 620; }}
      100% {{ stroke-dashoffset: 0; }}
    }}
    .kpi-dot {{ animation: kpiBlink 2.8s ease-in-out infinite; }}
    .wave-pulse {{ stroke-dasharray: 85 535; animation: waveFlow 4.8s linear infinite; }}
  ]]></style>

  <rect x="1" y="1" width="898" height="312" rx="18" fill="url(#tel-bg-{mode})" stroke="{p['border']}" stroke-width="1.2"/>

  <!-- Header -->
  <circle cx="28" cy="27" r="4" fill="{p['emerald']}" class="kpi-dot"/>
  <text x="40" y="31" class="mono" font-size="11.5" font-weight="700" letter-spacing="0.9" fill="{p['ink']}">LIVE TELEMETRY</text>
  <text x="164" y="31" class="sans" font-size="12" fill="{p['ink_muted']}">开发与创作实时数据驾驶舱</text>
  <text x="876" y="31" text-anchor="end" class="mono" font-size="10.5" fill="{p['ink_dim']}">AUTO-SYNCED · {escape(updated_date)} UTC+8</text>

  <!-- 4 Top KPI Tiles -->
  {kpis_svg}

  <!-- Bottom-Left: Top Languages -->
  <rect x="24" y="140" width="420" height="152" rx="12" fill="{p['card_solid']}" stroke="{p['border']}" stroke-width="1"/>
  <text x="42" y="161" class="mono" font-size="10.8" font-weight="700" letter-spacing="0.8" fill="{p['sakura']}">TOP LANGUAGES</text>
  <text x="424" y="161" text-anchor="end" class="sans" font-size="10.8" fill="{p['ink_dim']}">原创项目技术分布</text>
  <g>
    {langs_svg}
  </g>

  <!-- Bottom-Right: 12-Month Activity Wave -->
  <rect x="456" y="140" width="420" height="152" rx="12" fill="{p['card_solid']}" stroke="{p['border']}" stroke-width="1"/>
  <text x="474" y="161" class="mono" font-size="10.8" font-weight="700" letter-spacing="0.8" fill="{p['cyan']}">ACTIVITY PULSE</text>
  <rect x="752" y="148" width="108" height="20" rx="10" fill="{p['sakura']}" fill-opacity="0.14"/>
  <text x="806" y="161.5" text-anchor="middle" class="mono" font-size="10" font-weight="700" fill="{p['sakura']}">{escape(peak_label)}</text>

  <!-- Subtle Horizontal Chart Gridlines -->
  <line x1="476" y1="186" x2="856" y2="186" stroke="{p['border_soft']}" stroke-width="1" stroke-dasharray="3 4"/>
  <line x1="476" y1="223" x2="856" y2="223" stroke="{p['border_soft']}" stroke-width="1" stroke-dasharray="3 4"/>
  <line x1="476" y1="260" x2="856" y2="260" stroke="{p['border']}" stroke-width="1"/>

  <!-- Gradient Fill + Always-Visible Base Curve + Flowing Neon Pulse Overlay -->
  <path d="{area_d}" fill="url(#wave-fill-{mode})"/>
  <path d="{curve_d}" stroke="url(#wave-stroke-{mode})" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" fill="none" opacity="0.88"/>
  <path class="wave-pulse" d="{curve_d}" stroke="#ffffff" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" fill="none" opacity="0.72"/>

  <!-- Markers & Month Axis -->
  <g>
    {wave_markers_svg}
  </g>

  <!-- Luminous Signal Orb Gliding Along Exact Data Curve -->
  <g>
    <circle cx="0" cy="0" r="9.5" fill="url(#orb-glow-{mode})"/>
    <circle cx="0" cy="0" r="3.2" fill="#ffffff" stroke="{p['sakura']}" stroke-width="1.6"/>
    <animateMotion dur="6.5s" repeatCount="indefinite" rotate="auto">
      <mpath href="#activity-curve-{mode}"/>
    </animateMotion>
  </g>
</svg>
'''


def build_footer_svg(mode: str) -> str:
    p = theme_palette(mode)
    # Periodic wave path with exact wavelength = 450px tiled across 1350px
    wave1 = (
        "M0,56 Q112.5,24 225,56 T450,56 T675,56 T900,56 T1125,56 T1350,56 "
        "L1350,126 L0,126 Z"
    )
    wave2 = (
        "M0,70 Q112.5,98 225,70 T450,70 T675,70 T900,70 T1125,70 T1350,70 "
        "L1350,126 L0,126 Z"
    )
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="122" viewBox="0 0 900 122" fill="none">
  <defs>
    <clipPath id="ft-clip-{mode}">
      <rect x="1" y="1" width="898" height="120" rx="18"/>
    </clipPath>
    <linearGradient id="ft-bg-{mode}" x1="0" y1="0" x2="900" y2="122" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['bg0']}"/>
      <stop offset="100%" stop-color="{p['bg1']}"/>
    </linearGradient>
    <linearGradient id="ft-w1-{mode}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{p['sakura']}" stop-opacity="0.24"/>
      <stop offset="50%" stop-color="{p['violet']}" stop-opacity="0.22"/>
      <stop offset="100%" stop-color="{p['cyan']}" stop-opacity="0.24"/>
    </linearGradient>
    <linearGradient id="ft-w2-{mode}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{p['cyan']}" stop-opacity="0.20"/>
      <stop offset="50%" stop-color="{p['sakura']}" stop-opacity="0.20"/>
      <stop offset="100%" stop-color="{p['violet']}" stop-opacity="0.20"/>
    </linearGradient>
    <linearGradient id="ft-text-{mode}" x1="280" y1="0" x2="620" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['sakura']}"/>
      <stop offset="50%" stop-color="{p['violet']}"/>
      <stop offset="100%" stop-color="{p['cyan']}"/>
    </linearGradient>
  </defs>
  <style><![CDATA[
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes waveA {{
      0% {{ transform: translateX(0px); }}
      100% {{ transform: translateX(-450px); }}
    }}
    @keyframes waveB {{
      0% {{ transform: translateX(-450px); }}
      100% {{ transform: translateX(0px); }}
    }}
    @keyframes twinkle {{
      0%, 100% {{ opacity: 0.25; }}
      50% {{ opacity: 0.95; }}
    }}
    .wave-a {{ animation: waveA 11s linear infinite; }}
    .wave-b {{ animation: waveB 15s linear infinite; }}
    .tw1 {{ animation: twinkle 3.2s ease-in-out infinite; }}
    .tw2 {{ animation: twinkle 4.1s ease-in-out -1.4s infinite; }}
    .tw3 {{ animation: twinkle 3.7s ease-in-out -2.2s infinite; }}
  ]]></style>

  <g clip-path="url(#ft-clip-{mode})">
    <rect x="0" y="0" width="900" height="122" fill="url(#ft-bg-{mode})"/>
    <path class="wave-a" d="{wave1}" fill="url(#ft-w1-{mode})"/>
    <path class="wave-b" d="{wave2}" fill="url(#ft-w2-{mode})"/>

    <!-- Subtle Twinkling Stars -->
    <circle class="tw1" cx="128" cy="30" r="1.8" fill="{p['sakura']}"/>
    <circle class="tw2" cx="242" cy="48" r="1.4" fill="{p['cyan']}"/>
    <circle class="tw3" cx="688" cy="28" r="1.8" fill="{p['violet']}"/>
    <circle class="tw1" cx="776" cy="44" r="1.5" fill="{p['sakura']}"/>

    <text x="450" y="54" text-anchor="middle" class="sans" font-size="18" font-weight="800" fill="url(#ft-text-{mode})">保持好奇，持续动手 · Keep Coding ✦</text>
    <text x="450" y="82" text-anchor="middle" class="mono" font-size="11.2" fill="{p['ink_muted']}">sakurajh.xyz  ·  sakura.work.gd  ·  Auto-refreshed daily via GitHub Actions</text>
  </g>
  <rect x="1" y="1" width="898" height="120" rx="18" stroke="{p['border']}" stroke-width="1.2"/>
</svg>
'''


def sync_readme_blog_posts(posts: List[Dict[str, str]]) -> None:
    if not README_PATH.exists() or not posts:
        return
    text = README_PATH.read_text(encoding="utf-8")
    start_tag = "<!-- BLOG-POSTS:START -->"
    end_tag = "<!-- BLOG-POSTS:END -->"
    if start_tag not in text or end_tag not in text:
        return

    lines = [
        f'        <li><code>{escape(p["date"])}</code> · <a href="{escape(p["link"])}"><b>{escape(p["title"])}</b></a></li>'
        for p in posts[:4]
    ]
    replacement = f"{start_tag}\n" + "\n".join(lines) + f"\n        {end_tag}"
    new_text = re.sub(
        re.escape(start_tag) + r"[\s\S]*?" + re.escape(end_tag),
        lambda _: replacement,
        text,
        count=1,
    )
    if new_text != text:
        README_PATH.write_text(new_text, encoding="utf-8")
        print("[ok] Updated README blog posts block")


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    cache = load_cache()
    csdn = load_csdn()

    data = fetch_github_core(token, cache)
    data = fetch_github_contributions(data)
    posts = fetch_blog_posts(data.get("blog_posts") or [])
    data["csdn"] = csdn
    data["blog_posts"] = posts
    data["updated_date"] = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d")

    CACHE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    outputs = {
        "hero-dark.svg": build_hero_svg("dark", data),
        "hero-light.svg": build_hero_svg("light", data),
        "divider-dark.svg": build_divider_svg("dark"),
        "divider-light.svg": build_divider_svg("light"),
        "stack-dark.svg": build_stack_svg("dark"),
        "stack-light.svg": build_stack_svg("light"),
        "telemetry-dark.svg": build_telemetry_svg("dark", data),
        "telemetry-light.svg": build_telemetry_svg("light", data),
        "footer-dark.svg": build_footer_svg("dark"),
        "footer-light.svg": build_footer_svg("light"),
    }
    for filename, svg_content in outputs.items():
        (ASSETS_DIR / filename).write_text(svg_content, encoding="utf-8")

    sync_readme_blog_posts(posts)
    print(f"[ok] Generated {len(outputs)} animated SVGs in {ASSETS_DIR}")
    print(
        f"[ok] Stats: repos={data.get('public_repos')}, stars={data.get('stars')}, "
        f"contribs_year={data.get('contributions_year')}, csdn_views={csdn.get('views')}, "
        f"blog_posts={len(posts)}"
    )


if __name__ == "__main__":
    main()
