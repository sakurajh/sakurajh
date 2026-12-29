#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate v5 Obsidian & Brushed Champagne Gold prestige animated SVGs and sync blog RSS."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import re
import sys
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
BLOG_BASE_POST_COUNT = 109

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

FONT_SERIF = (
    "'Georgia', 'Didot', 'Bodoni MT', 'Songti SC', 'STSong', 'Times New Roman', serif"
)
FONT_SANS = (
    "-apple-system, BlinkMacSystemFont, 'SF Pro Display', 'Inter', "
    "'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', 'Segoe UI', sans-serif"
)
FONT_MONO = (
    "'SF Mono', 'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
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
            size_kb = max(1, int(r.get("size") or 1))
            weight = 1.0 + 0.18 * math.log10(min(size_kb, 50000) + 10)
            lang_scores[lang] = lang_scores.get(lang, 0.0) + weight

        if any((r.get("name") or "").lower() == "python-emotion-system" for r in own_repos):
            lang_scores["Python"] = lang_scores.get("Python", 0.0) + 1.15

        total_score = sum(lang_scores.values()) or 1.0
        sorted_langs = sorted(lang_scores.items(), key=lambda kv: kv[1], reverse=True)
        top_langs = [
            {"name": name, "pct": round(score * 100.0 / total_score, 1)}
            for name, score in sorted_langs[:5]
        ]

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
    result = dict(fallback)
    try:
        html = http_get_text(f"https://github.com/users/{USERNAME}/contributions")
        m_total = re.search(r"([\d,]+)\s+contributions?\s+in\s+the\s+last\s+year", html)
        total_year = int(m_total.group(1).replace(",", "")) if m_total else 0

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
            active_days = sum(1 for v in daily.values() if v > 0)
            peak_day_count = max(daily.values()) if daily else 0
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
    total = 0.0
    for ch in text:
        code = ord(ch)
        if code > 0x2E7F:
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


def truncate_display(text: str, max_px: float, font_size: float = 12.2) -> str:
    if measure_text_px(text, font_size) <= max_px:
        return text
    out = ""
    for ch in text:
        if measure_text_px(out + ch + "…", font_size) > max_px:
            return out.rstrip() + "…"
        out += ch
    return out


def palette(mode: str) -> Dict[str, Any]:
    # Clean Porcelain White & Sakura Pink aesthetic across both GitHub themes
    border_col = "#f3c6d8" if mode == "dark" else "#f5d0e0"
    page_bg = "#0d1117" if mode == "dark" else "#ffffff"
    return {
        "page": page_bg,
        "bg0": "#ffffff",
        "bg1": "#fff8fb",
        "bg2": "#fff3f8",
        "card": "#ffffff",
        "card_hi": "#fff9fc",
        "border": border_col,
        "border_gold": "#f49ac1",
        "rule": "#fce7f1",
        "grid": "#fdf0f6",
        "ink": "#241b26",
        "ink_mid": "#4c3e52",
        "ink_sub": "#7a6980",
        "ink_dim": "#a494aa",
        "gold": "#ec4899",       # Vibrant clean sakura pink
        "gold_hi": "#f9a8d4",    # Soft petal blush highlight
        "gold_deep": "#f472b6",  # Medium sakura rose
        "silver": "#d889b0",     # Dusty rose-silver for secondary CAD lines
        "steel": "#f472b6",      # Sakura rose accent
        "emerald": "#f472b6",    # Unified pink indicator dot
        "sheen": "#fbcfe8",
        "petal_1": "#f9a8d4",
        "petal_2": "#f472b6",
        "petal_3": "#fbcfe8",
        "dial_colors": ["#ec4899", "#f472b6", "#f9a8d4", "#c08497", "#fde2ee"],
    }


def build_falling_petals(
    mode: str,
    specs: List[Tuple[float, float, float, float, int]],
    travel_y: float,
    p: Dict[str, Any],
    prefix: str,
) -> str:
    """Build smooth diagonally drifting & tumbling sakura petals (negative delays => active at t=0)."""
    colors = [p["petal_1"], p["petal_2"], p["petal_3"]]
    nodes = []
    for i, (px, dur, delay, sc, ci) in enumerate(specs):
        cls = f"{prefix}-pa" if i % 2 == 0 else f"{prefix}-pb"
        col = colors[ci % len(colors)]
        nodes.append(
            f'<g transform="translate({px:.1f}, -16)">'
            f'<g class="{cls}" style="animation-duration:{dur:.1f}s;animation-delay:{delay:.1f}s;">'
            f'<path d="M0,-7.2 C4.2,-6.8 6.8,-1.8 4.7,3.6 C3.1,6.8 1.1,7.5 0,5.0 '
            f'C-1.1,7.5 -3.1,6.8 -4.7,3.6 C-6.8,-1.8 -4.2,-6.8 0,-7.2 Z" '
            f'fill="{col}" opacity="0.82" transform="scale({sc:.2f})"/>'
            f"</g></g>"
        )
    return "\n      ".join(nodes)


def corner_marks(x: float, y: float, w: float, h: float, col: str, length: float = 9.0) -> str:
    """Precision engraved corner registration brackets (Leica / architectural blueprint signature)."""
    x2, y2 = x + w, y + h
    return (
        f'<path d="M{x:.1f},{y + length:.1f} V{y:.1f} H{x + length:.1f} '
        f'M{x2 - length:.1f},{y:.1f} H{x2:.1f} V{y + length:.1f} '
        f'M{x2:.1f},{y2 - length:.1f} V{y2:.1f} H{x2 - length:.1f} '
        f'M{x + length:.1f},{y2:.1f} H{x:.1f} V{y2 - length:.1f}" '
        f'stroke="{col}" stroke-width="1.2" fill="none" opacity="0.72"/>'
    )


def build_compass_ticks(cx: float, cy: float, r: float, count: int, col_major: str, col_minor: str) -> str:
    nodes = []
    for i in range(count):
        ang = math.radians(i * (360.0 / count))
        is_major = (i % (count // 12) == 0)
        r_in = r - (7.0 if is_major else 3.5)
        x1 = cx + r_in * math.cos(ang)
        y1 = cy + r_in * math.sin(ang)
        x2 = cx + r * math.cos(ang)
        y2 = cy + r * math.sin(ang)
        col = col_major if is_major else col_minor
        sw = "1.2" if is_major else "0.7"
        nodes.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{col}" stroke-width="{sw}"/>')
    return "\n      ".join(nodes)


def build_hero_svg(mode: str, data: Dict[str, Any]) -> str:
    """Obsidian & Brushed Champagne Gold Prestige Hero with animated 3D Celestial Armillary Sphere."""
    p = palette(mode)
    public_repos = int(data.get("public_repos", 24))
    stars = int(data.get("stars", 16))
    csdn_views = fmt_compact_num(int(data.get("csdn", {}).get("views", 55660)))

    # 72 precision degree ticks on outer rotating astrolabe ring (centered at 696, 152, r=104)
    ticks_svg = build_compass_ticks(696, 152, 104, 72, p["gold"], p["border"])

    # 16 gracefully drifting sakura petals across the clean white & pink Hero
    hero_petals = build_falling_petals(
        mode,
        [
            (92, 10.6, -1.4, 1.05, 0),
            (178, 13.8, -6.2, 0.72, 1),
            (256, 9.8, -3.5, 0.92, 2),
            (334, 14.4, -9.8, 0.68, 0),
            (412, 11.2, -5.1, 1.12, 1),
            (496, 12.8, -2.0, 0.80, 0),
            (568, 10.2, -7.4, 0.96, 2),
            (638, 14.0, -11.2, 0.70, 1),
            (704, 11.6, -4.3, 1.02, 0),
            (772, 12.4, -8.5, 0.86, 2),
            (836, 9.6, -0.9, 1.08, 1),
            (884, 13.2, -6.8, 0.76, 0),
            (142, 15.2, -12.4, 0.62, 2),
            (378, 13.4, -8.1, 0.74, 0),
            (606, 14.8, -10.6, 0.66, 1),
            (806, 11.0, -3.1, 0.90, 0),
        ],
        388.0,
        p,
        "hr",
    )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="354" viewBox="0 0 900 354" fill="none">
  <defs>
    <clipPath id="hero-clip-{mode}">
      <rect x="1" y="1" width="898" height="352" rx="14"/>
    </clipPath>
    <linearGradient id="hero-bg-{mode}" x1="0" y1="0" x2="900" y2="354" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['bg0']}"/>
      <stop offset="58%" stop-color="{p['bg1']}"/>
      <stop offset="100%" stop-color="{p['bg2']}"/>
    </linearGradient>
    <!-- Clean Platinum-to-Ice-Blue Minimalist Title Gradient -->
    <linearGradient id="gold-metal-{mode}" x1="48" y1="90" x2="460" y2="150" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['ink']}"/>
      <stop offset="40%" stop-color="{p['gold']}">
        <animate attributeName="offset" values="0.15;0.85;0.15" dur="8.5s" repeatCount="indefinite"/>
      </stop>
      <stop offset="75%" stop-color="{p['ink']}"/>
      <stop offset="100%" stop-color="{p['silver']}"/>
    </linearGradient>
    <linearGradient id="gold-rule-{mode}" x1="48" y1="0" x2="360" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['gold']}" stop-opacity="0.95"/>
      <stop offset="65%" stop-color="{p['gold_hi']}" stop-opacity="0.45"/>
      <stop offset="100%" stop-color="{p['gold']}" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="frame-glint-{mode}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{p['gold']}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{p['gold_hi']}" stop-opacity="0.9"/>
      <stop offset="100%" stop-color="{p['gold']}" stop-opacity="0"/>
    </linearGradient>
    <radialGradient id="astro-aura-{mode}" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{p['gold']}" stop-opacity="0.26"/>
      <stop offset="52%" stop-color="{p['gold']}" stop-opacity="0.08"/>
      <stop offset="100%" stop-color="{p['gold']}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="core-glow-{mode}" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{p['gold_hi']}" stop-opacity="0.95"/>
      <stop offset="45%" stop-color="{p['gold']}" stop-opacity="0.45"/>
      <stop offset="100%" stop-color="{p['gold']}" stop-opacity="0"/>
    </radialGradient>
    <pattern id="eng-grid-{mode}" width="32" height="32" patternUnits="userSpaceOnUse">
      <path d="M32,0 L0,0 0,32" stroke="{p['grid']}" stroke-width="0.7" fill="none"/>
    </pattern>
  </defs>

  <style><![CDATA[
    .serif {{ font-family: {FONT_SERIF}; }}
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes spinCW {{ 0%{{transform:rotate(0deg);}} 100%{{transform:rotate(360deg);}} }}
    @keyframes spinCCW {{ 0%{{transform:rotate(360deg);}} 100%{{transform:rotate(0deg);}} }}
    @keyframes pulseCore {{ 0%,100%{{opacity:0.65;transform:scale(0.95);}} 50%{{opacity:1;transform:scale(1.06);}} }}
    @keyframes borderSweep {{ 0%{{stroke-dashoffset:2500;}} 100%{{stroke-dashoffset:0;}} }}
    @keyframes statusBeat {{ 0%,100%{{opacity:0.45;}} 50%{{opacity:1;}} }}
    @keyframes hrFallA {{
      0% {{ transform: translate(0px, 0px) rotate(0deg) scaleX(1); opacity: 0; }}
      10% {{ opacity: 0.92; }}
      45% {{ transform: translate(-54px, 170px) rotate(145deg) scaleX(0.62); }}
      88% {{ opacity: 0.82; }}
      100% {{ transform: translate(-116px, 388px) rotate(310deg) scaleX(0.95); opacity: 0; }}
    }}
    @keyframes hrFallB {{
      0% {{ transform: translate(0px, 0px) rotate(22deg) scaleX(0.85); opacity: 0; }}
      12% {{ opacity: 0.88; }}
      52% {{ transform: translate(-72px, 195px) rotate(-140deg) scaleX(0.55); }}
      88% {{ opacity: 0.78; }}
      100% {{ transform: translate(-138px, 388px) rotate(-295deg) scaleX(1); opacity: 0; }}
    }}
    .dial-cw {{ transform-origin: 696px 152px; animation: spinCW 64s linear infinite; }}
    .dial-ccw {{ transform-origin: 696px 152px; animation: spinCCW 38s linear infinite; }}
    .core-rot {{ transform-origin: 696px 152px; animation: spinCW 22s linear infinite; }}
    .core-pulse {{ transform-origin: 696px 152px; animation: pulseCore 4.4s ease-in-out infinite; }}
    .frame-sweep {{ stroke-dasharray: 260 2240; animation: borderSweep 11s linear infinite; }}
    .beat {{ animation: statusBeat 3.2s ease-in-out infinite; }}
    .hr-pa {{ animation: hrFallA 11s linear infinite; }}
    .hr-pb {{ animation: hrFallB 13s linear infinite; }}
  ]]></style>

  <g clip-path="url(#hero-clip-{mode})">
    <rect x="0" y="0" width="900" height="354" fill="url(#hero-bg-{mode})"/>
    <!-- Architectural Fine Blueprint Grid -->
    <rect x="0" y="0" width="900" height="354" fill="url(#eng-grid-{mode})" opacity="0.65"/>

    <!-- Soft Champagne Radiance behind Armillary Sphere -->
    <circle cx="696" cy="152" r="158" fill="url(#astro-aura-{mode})"/>

    <!-- Falling Sakura Petals Layer -->
    <g>
      {hero_petals}
    </g>

    <!-- Precision Corner Registration Marks -->
    {corner_marks(18, 18, 864, 318, p['gold_deep'], 11)}

    <!-- RIGHT CENTERPIECE: Animated 3D Precision Celestial Armillary Sphere -->
    <g>
      <!-- Static Crosshair Axes -->
      <line x1="564" y1="152" x2="828" y2="152" stroke="{p['border']}" stroke-width="0.8" stroke-dasharray="3 5"/>
      <line x1="696" y1="26" x2="696" y2="278" stroke="{p['border']}" stroke-width="0.8" stroke-dasharray="3 5"/>

      <!-- Outer Rotating Graduated Degree Compass -->
      <g class="dial-cw">
        <circle cx="696" cy="152" r="108" stroke="{p['border_gold']}" stroke-width="1" stroke-dasharray="16 6 4 6"/>
        <circle cx="696" cy="152" r="104" stroke="{p['border']}" stroke-width="0.8"/>
        {ticks_svg}
        <text x="696" y="38" text-anchor="middle" class="mono" font-size="8.0" fill="{p['gold']}">000°</text>
        <text x="812" y="155" text-anchor="start" class="mono" font-size="8.0" fill="{p['ink_dim']}">090°</text>
        <text x="696" y="272" text-anchor="middle" class="mono" font-size="8.0" fill="{p['ink_dim']}">180°</text>
        <text x="580" y="155" text-anchor="end" class="mono" font-size="8.0" fill="{p['ink_dim']}">270°</text>
      </g>

      <!-- Counter-Rotating Precision Inner Calibration Ring -->
      <g class="dial-ccw">
        <circle cx="696" cy="152" r="85" stroke="{p['gold']}" stroke-opacity="0.44" stroke-width="1.2" stroke-dasharray="68 24 28 24"/>
        <circle cx="696" cy="67" r="2.8" fill="{p['gold_hi']}"/>
        <circle cx="696" cy="237" r="2.2" fill="{p['silver']}"/>
      </g>

      <!-- Three 3D-Tilted Intersecting Golden/Platinum Orbits with Live Orbiting Nodes -->
      <g transform="translate(696, 152)">
        <!-- Orbit 1 (Brushed Gold) -->
        <g transform="rotate(-24)">
          <ellipse rx="90" ry="34" stroke="{p['gold']}" stroke-opacity="0.74" stroke-width="1.35"/>
          <circle r="3.8" fill="{p['gold_hi']}">
            <animateMotion dur="8.4s" repeatCount="indefinite" path="M-90,0 A90,34 0 1,0 90,0 A90,34 0 1,0 -90,0"/>
          </circle>
        </g>
        <!-- Orbit 2 (Titanium Silver) -->
        <g transform="rotate(34)">
          <ellipse rx="86" ry="30" stroke="{p['silver']}" stroke-opacity="0.60" stroke-width="1.2"/>
          <circle r="3.4" fill="{p['silver']}">
            <animateMotion dur="11.2s" repeatCount="indefinite" path="M86,0 A86,30 0 1,0 -86,0 A86,30 0 1,0 86,0"/>
          </circle>
        </g>
        <!-- Orbit 3 (Steel Blue Whisper) -->
        <g transform="rotate(82)">
          <ellipse rx="82" ry="27" stroke="{p['steel']}" stroke-opacity="0.54" stroke-width="1.1"/>
          <circle r="3.0" fill="{p['gold']}">
            <animateMotion dur="9.6s" repeatCount="indefinite" path="M-82,0 A82,27 0 1,0 82,0 A82,27 0 1,0 -82,0"/>
          </circle>
        </g>
      </g>

      <!-- Central Rotating Wireframe Geodesic Core -->
      <g class="core-rot">
        <polygon points="696,118 725,135 725,169 696,186 667,169 667,135" stroke="{p['gold']}" stroke-opacity="0.68" stroke-width="1.1" fill="{p['gold']}" fill-opacity="0.05"/>
        <polygon points="696,127 717,152 696,177 675,152" stroke="{p['silver']}" stroke-opacity="0.58" stroke-width="1" fill="none"/>
      </g>
      <circle class="core-pulse" cx="696" cy="152" r="16" fill="url(#core-glow-{mode})"/>
      <circle cx="696" cy="152" r="4.4" fill="{p['gold_hi']}"/>
    </g>

    <!-- LEFT COMPOSITION: Engraved Prestige Typography -->
    <circle class="beat" cx="54" cy="52" r="3" fill="{p['gold']}"/>
    <text x="67" y="56" class="mono" font-size="10.5" font-weight="600" letter-spacing="2.4" fill="{p['gold']}">ENGINEERING  &amp;  DIGITAL  SYSTEMS</text>

    <!-- Clean Modern Architectural Wordmark -->
    <text x="48" y="132" class="sans" font-size="56" font-weight="800" letter-spacing="2.2" fill="url(#gold-metal-{mode})">SAKURAJH</text>

    <!-- Engraved CN Signature + Hairline Divider -->
    <text x="50" y="168" class="sans" font-size="20" font-weight="600" letter-spacing="1.2" fill="{p['ink']}">小赵</text>
    <line x1="106" y1="161" x2="132" y2="161" stroke="{p['gold']}" stroke-width="1.2"/>
    <text x="144" y="167" class="mono" font-size="11.5" letter-spacing="1.2" fill="{p['ink_sub']}">XI'AN  ·  EST. 2017</text>

    <!-- Brushed Metallic Accent Hairline -->
    <rect x="48" y="185" width="320" height="1.2" fill="url(#gold-rule-{mode})"/>

    <!-- Composed Positioning & Epigraph -->
    <text x="48" y="218" class="sans" font-size="15.0" font-weight="500" letter-spacing="0.4" fill="{p['ink_mid']}">三维数字孪生  ·  科学计算工程  ·  全栈与嵌入式系统</text>
    <text x="48" y="248" class="serif" font-size="13.8" font-style="italic" fill="{p['ink_sub']}">「不必仰望别人，自己亦是风景」</text>

    <!-- Bottom Engraved Precision Chassis Spec Bar -->
    <line x1="48" y1="286" x2="852" y2="286" stroke="{p['rule']}" stroke-width="1"/>
    <g class="mono" font-size="10.5" letter-spacing="1.0">
      <text x="48" y="313" fill="{p['gold']}">PORTAL</text>
      <text x="106" y="313" fill="{p['ink_mid']}">sakurajh.xyz</text>
      <text x="218" y="313" fill="{p['border_gold']}">|</text>
      <text x="236" y="313" fill="{p['gold']}">JOURNAL</text>
      <text x="302" y="313" fill="{p['ink_mid']}">sakura.work.gd</text>
      <text x="424" y="313" fill="{p['border_gold']}">|</text>
      <text x="442" y="313" fill="{p['gold']}">INDEX</text>
      <text x="492" y="313" fill="{p['ink_sub']}">{public_repos} REPOS · ★ {stars} · CSDN {csdn_views}+</text>
      <text x="852" y="313" text-anchor="end" fill="{p['ink_dim']}">UTC+8  ·  LIVE</text>
    </g>
  </g>

  <!-- Crisp Static Metallic Frame + Slow Golden Glint Sweep -->
  <rect x="1" y="1" width="898" height="352" rx="14" stroke="{p['border']}" stroke-width="1.1"/>
  <rect class="frame-sweep" x="1" y="1" width="898" height="352" rx="14" stroke="url(#frame-glint-{mode})" stroke-width="1.5"/>
</svg>
'''


def build_nav_plate_svg(
    mode: str,
    pid: str,
    index_no: str,
    title: str,
    subtitle: str,
    delay: float,
) -> str:
    p = palette(mode)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="216" height="58" viewBox="0 0 216 58" fill="none">
  <defs>
    <clipPath id="np-clip-{pid}-{mode}"><rect x="1" y="1" width="214" height="56" rx="10"/></clipPath>
    <linearGradient id="np-bg-{pid}-{mode}" x1="0" y1="0" x2="216" y2="58" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['card']}"/>
      <stop offset="100%" stop-color="{p['card_hi']}"/>
    </linearGradient>
    <linearGradient id="np-sheen-{pid}-{mode}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{p['sheen']}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{p['sheen']}" stop-opacity="0.14"/>
      <stop offset="100%" stop-color="{p['sheen']}" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <style><![CDATA[
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes plateGlint {{
      0%, 66% {{ transform: translateX(-85px) skewX(-22deg); }}
      100% {{ transform: translateX(295px) skewX(-22deg); }}
    }}
    .glint {{ animation: plateGlint 6.4s ease-in-out {delay:.1f}s infinite; }}
  ]]></style>
  <g clip-path="url(#np-clip-{pid}-{mode})">
    <rect x="0" y="0" width="216" height="58" fill="url(#np-bg-{pid}-{mode})"/>
    <rect x="0" y="12" width="2.6" height="34" rx="1.3" fill="{p['gold']}"/>
    <rect class="glint" x="0" y="0" width="60" height="58" fill="url(#np-sheen-{pid}-{mode})"/>
    <text x="16" y="21" class="mono" font-size="8.8" letter-spacing="1.4" fill="{p['gold']}">{escape(index_no)}</text>
    <text x="16" y="38" class="sans" font-size="13.0" font-weight="700" fill="{p['ink']}">{escape(title)}</text>
    <text x="16" y="51" class="mono" font-size="9.5" fill="{p['ink_sub']}">{escape(subtitle)}</text>
    <text x="200" y="34" text-anchor="end" class="mono" font-size="13" fill="{p['gold']}">↗</text>
  </g>
  <rect x="1" y="1" width="214" height="56" rx="10" stroke="{p['border']}" stroke-width="1"/>
</svg>
'''


def build_nav_plates(mode: str, data: Dict[str, Any]) -> Dict[str, str]:
    csdn_views = fmt_compact_num(int(data.get("csdn", {}).get("views", 55660)))
    return {
        f"nav-portal-{mode}.svg": build_nav_plate_svg(mode, "portal", "01 · PORTAL", "项目门户", "sakurajh.xyz", 0.0),
        f"nav-blog-{mode}.svg": build_nav_plate_svg(mode, "blog", "02 · JOURNAL", f"实战笔记 · {BLOG_BASE_POST_COUNT}+", "sakura.work.gd", 1.6),
        f"nav-csdn-{mode}.svg": build_nav_plate_svg(mode, "csdn", "03 · COLUMN", f"CSDN · {csdn_views}+", "Sakura_j_h_", 3.2),
        f"nav-email-{mode}.svg": build_nav_plate_svg(mode, "email", "04 · CONTACT", "邮件联系", "1853525104@qq.com", 4.8),
    }


def build_exhibition_plate_svg(
    mode: str,
    pid: str,
    num_label: str,
    badge: str,
    title: str,
    line1: str,
    line2: str,
    tags: List[str],
    cad_svg: str,
    extra_css: str = "",
) -> str:
    """Museum-grade Obsidian & Brushed Gold CAD Blueprint Exhibition Plate."""
    p = palette(mode)

    tag_nodes = []
    tx = 24.0
    for tg in tags:
        tw = round(max(48.0, measure_text_px(tg, 9.8) + 18.0), 1)
        tag_nodes.append(
            f'<rect x="{tx:.1f}" y="172" width="{tw:.1f}" height="21" rx="4" '
            f'fill="{p["bg0"]}" stroke="{p["border"]}" stroke-width="0.9"/>'
            f'<text x="{tx + tw / 2:.1f}" y="185.8" text-anchor="middle" class="mono" '
            f'font-size="9.5" font-weight="600" fill="{p["ink_mid"]}">{escape(tg)}</text>'
        )
        tx += tw + 7.0
    tags_svg = "\n    ".join(tag_nodes)

    bw = round(max(66.0, measure_text_px(badge, 9.2) + 20.0), 1)
    bx = 418.0 - bw

    # 3 subtle drifting sakura petals across each exhibition plate
    plate_petals = build_falling_petals(
        mode,
        [
            (180, 11.4, -2.2, 0.72, 0),
            (310, 13.6, -7.8, 0.62, 2),
            (416, 10.4, -4.6, 0.78, 1),
        ],
        242.0,
        p,
        f"pl{pid}",
    )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="442" height="216" viewBox="0 0 442 216" fill="none">
  <defs>
    <clipPath id="pl-clip-{pid}-{mode}"><rect x="1" y="1" width="440" height="214" rx="12"/></clipPath>
    <linearGradient id="pl-bg-{pid}-{mode}" x1="0" y1="0" x2="442" y2="216" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['card']}"/>
      <stop offset="100%" stop-color="{p['card_hi']}"/>
    </linearGradient>
    <radialGradient id="pl-aura-{pid}-{mode}" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{p['gold']}" stop-opacity="0.14"/>
      <stop offset="100%" stop-color="{p['gold']}" stop-opacity="0"/>
    </radialGradient>
    <pattern id="pl-grid-{pid}-{mode}" width="20" height="20" patternUnits="userSpaceOnUse">
      <path d="M20,0 L0,0 0,20" stroke="{p['grid']}" stroke-width="0.6" fill="none"/>
    </pattern>
  </defs>
  <style><![CDATA[
    .serif {{ font-family: {FONT_SERIF}; }}
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes cadBeat {{ 0%,100%{{opacity:0.4;}} 50%{{opacity:1;}} }}
    @keyframes plFallA {{
      0% {{ transform: translate(0px, 0px) rotate(0deg); opacity: 0; }}
      14% {{ opacity: 0.78; }}
      86% {{ opacity: 0.68; }}
      100% {{ transform: translate(-68px, 242px) rotate(240deg); opacity: 0; }}
    }}
    @keyframes plFallB {{
      0% {{ transform: translate(0px, 0px) rotate(20deg); opacity: 0; }}
      14% {{ opacity: 0.72; }}
      86% {{ opacity: 0.62; }}
      100% {{ transform: translate(-84px, 242px) rotate(-220deg); opacity: 0; }}
    }}
    .cad-beat {{ animation: cadBeat 2.8s ease-in-out infinite; }}
    .pl{pid}-pa {{ animation: plFallA 11s linear infinite; }}
    .pl{pid}-pb {{ animation: plFallB 13s linear infinite; }}
    {extra_css}
  ]]></style>

  <g clip-path="url(#pl-clip-{pid}-{mode})">
    <rect x="0" y="0" width="442" height="216" fill="url(#pl-bg-{pid}-{mode})"/>
    <!-- Precision CAD Drafting Grid on Right Artwork Bay -->
    <rect x="278" y="0" width="164" height="216" fill="url(#pl-grid-{pid}-{mode})" opacity="0.85"/>
    <line x1="278" y1="16" x2="278" y2="200" stroke="{p['rule']}" stroke-width="1"/>
    <circle cx="360" cy="114" r="90" fill="url(#pl-aura-{pid}-{mode})"/>
    <g>{plate_petals}</g>

    <!-- Top Golden Accent Bar & Corner Registration Marks -->
    <rect x="24" y="1" width="72" height="2.2" fill="{p['gold']}"/>
    {corner_marks(12, 12, 418, 192, p['border_gold'], 7)}

    <!-- Header Index & Status -->
    <text x="24" y="33" class="mono" font-size="9.6" font-weight="600" letter-spacing="1.4" fill="{p['gold']}">{escape(num_label)}</text>
    <rect x="{bx:.1f}" y="19" width="{bw:.1f}" height="20" rx="4" fill="{p['gold']}" fill-opacity="0.12" stroke="{p['border_gold']}" stroke-width="0.9"/>
    <text x="{bx + bw / 2:.1f}" y="32.2" text-anchor="middle" class="mono" font-size="9.0" font-weight="700" fill="{p['gold']}">{escape(badge)}</text>

    <!-- Editorial Title & Copy -->
    <text x="24" y="72" class="sans" font-size="18.0" font-weight="700" fill="{p['ink']}">{escape(title)}</text>
    <line x1="24" y1="84" x2="110" y2="84" stroke="{p['border_gold']}" stroke-width="0.9" opacity="0.7"/>
    <text x="24" y="109" class="sans" font-size="12.2" fill="{p['ink_mid']}">{escape(line1)}</text>
    <text x="24" y="130" class="sans" font-size="12.0" fill="{p['ink_sub']}">{escape(line2)}</text>

    <!-- Spec Tags -->
    {tags_svg}

    <!-- Right-Side Animated Precision CAD Technical Drawing -->
    <g transform="translate(288, 46)">
      {cad_svg}
    </g>
  </g>
  <rect x="1" y="1" width="440" height="214" rx="12" stroke="{p['border']}" stroke-width="1.1"/>
</svg>
'''


def build_exhibition_plates(mode: str) -> Dict[str, str]:
    p = palette(mode)

    # Plate I: Precision CAD Blueprint 6-Axis Articulated Robotic Arm
    cad_arm = f'''
      <!-- Base Calibration Datum -->
      <ellipse cx="68" cy="126" rx="50" ry="12" stroke="{p['border_gold']}" stroke-width="1" stroke-dasharray="4 3"/>
      <ellipse cx="68" cy="126" rx="30" ry="7" stroke="{p['gold']}" stroke-width="1" fill="{p['gold']}" fill-opacity="0.08"/>
      <rect x="52" y="114" width="32" height="12" rx="2" fill="{p['bg0']}" stroke="{p['gold']}" stroke-width="1.3"/>
      <!-- Angular Datum Arc -->
      <path d="M52,96 A24,24 0 0 1 82,92" stroke="{p['silver']}" stroke-width="0.9" stroke-dasharray="2 2"/>
      <text x="86" y="96" class="mono" font-size="7.8" fill="{p['ink_dim']}">θ₁</text>
      <!-- Articulated Lower Link -->
      <g class="cad-base">
        <line x1="68" y1="114" x2="42" y2="66" stroke="{p['gold']}" stroke-width="5.5" stroke-linecap="round"/>
        <line x1="68" y1="114" x2="42" y2="66" stroke="{p['bg0']}" stroke-width="1.8" stroke-linecap="round"/>
        <circle cx="68" cy="114" r="6.5" fill="{p['bg0']}" stroke="{p['gold']}" stroke-width="1.8"/>
        <circle cx="68" cy="114" r="2.2" fill="{p['gold_hi']}"/>
        <!-- Upper Forearm -->
        <g class="cad-elbow">
          <line x1="42" y1="66" x2="100" y2="38" stroke="{p['silver']}" stroke-width="4.4" stroke-linecap="round"/>
          <line x1="42" y1="66" x2="100" y2="38" stroke="{p['bg0']}" stroke-width="1.2" stroke-linecap="round"/>
          <circle cx="42" cy="66" r="6" fill="{p['bg0']}" stroke="{p['silver']}" stroke-width="1.7"/>
          <circle cx="42" cy="66" r="2" fill="{p['gold']}"/>
          <!-- Wrist & Precision Reticle -->
          <g class="cad-wrist">
            <line x1="100" y1="38" x2="114" y2="54" stroke="{p['gold']}" stroke-width="2.6" stroke-linecap="round"/>
            <circle cx="100" cy="38" r="4.5" fill="{p['bg0']}" stroke="{p['gold']}" stroke-width="1.5"/>
            <circle cx="116" cy="57" r="9" stroke="{p['gold']}" stroke-width="0.9" stroke-dasharray="2 2" class="cad-beat"/>
            <circle cx="116" cy="57" r="2.6" fill="{p['gold_hi']}"/>
          </g>
        </g>
      </g>
      <text x="68" y="148" text-anchor="middle" class="mono" font-size="8.2" letter-spacing="1.0" fill="{p['ink_dim']}">6-DOF KINEMATICS</text>
    '''
    css_arm = """
      @keyframes cadBase { 0%,100%{transform:rotate(-7deg);} 50%{transform:rotate(9deg);} }
      @keyframes cadElbow { 0%,100%{transform:rotate(11deg);} 50%{transform:rotate(-15deg);} }
      @keyframes cadWrist { 0%,100%{transform:rotate(-9deg);} 50%{transform:rotate(13deg);} }
      .cad-base { transform-origin: 68px 114px; animation: cadBase 5.6s ease-in-out infinite; }
      .cad-elbow { transform-origin: 42px 66px; animation: cadElbow 5.6s ease-in-out infinite; }
      .cad-wrist { transform-origin: 100px 38px; animation: cadWrist 4.2s ease-in-out infinite; }
    """

    # Plate II: Molecular Dynamics Lattice & HPC Cluster Nodes
    cad_hpc = f'''
      <g transform="translate(68, 60)">
        <ellipse rx="46" ry="17" stroke="{p['gold']}" stroke-opacity="0.78" stroke-width="1.2" transform="rotate(-24)"/>
        <ellipse rx="46" ry="17" stroke="{p['silver']}" stroke-opacity="0.62" stroke-width="1.1" transform="rotate(34)"/>
        <ellipse rx="46" ry="17" stroke="{p['steel']}" stroke-opacity="0.55" stroke-width="1.0" transform="rotate(88)"/>
        <circle r="10" fill="{p['gold']}" opacity="0.16" class="cad-beat"/>
        <circle r="4.6" fill="{p['gold_hi']}"/>
        <g transform="rotate(-24)">
          <circle r="3.4" fill="{p['gold_hi']}">
            <animateMotion dur="4.8s" repeatCount="indefinite" path="M-46,0 A46,17 0 1,0 46,0 A46,17 0 1,0 -46,0"/>
          </circle>
        </g>
        <g transform="rotate(34)">
          <circle r="3.0" fill="{p['silver']}">
            <animateMotion dur="5.8s" repeatCount="indefinite" path="M46,0 A46,17 0 1,0 -46,0 A46,17 0 1,0 46,0"/>
          </circle>
        </g>
      </g>
      <!-- Precision Cluster Chassis Readout -->
      <rect x="20" y="116" width="96" height="18" rx="3" fill="{p['bg0']}" stroke="{p['border_gold']}" stroke-width="0.9"/>
      <circle cx="31" cy="125" r="2.4" fill="{p['emerald']}" class="cad-beat"/>
      <circle cx="41" cy="125" r="2.4" fill="{p['gold']}" class="cad-beat" style="animation-delay:0.6s;"/>
      <circle cx="51" cy="125" r="2.4" fill="{p['silver']}" class="cad-beat" style="animation-delay:1.2s;"/>
      <text x="108" y="128" text-anchor="end" class="mono" font-size="8.0" fill="{p['ink_sub']}">JSUB · GPU</text>
      <text x="68" y="148" text-anchor="middle" class="mono" font-size="8.2" letter-spacing="1.0" fill="{p['ink_dim']}">MD · HPC PIPELINE</text>
    '''

    # Plate III: Isometric Architectural 3D Wireframe Edifice
    cad_iso = f'''
      <ellipse cx="68" cy="130" rx="38" ry="8" stroke="{p['border_gold']}" stroke-width="0.9" stroke-dasharray="3 3" class="iso-sh"/>
      <g class="iso-edifice">
        <!-- Outer Isometric Structural Prism -->
        <polygon points="68,20 110,43 68,66 26,43" fill="{p['gold']}" fill-opacity="0.12" stroke="{p['gold']}" stroke-width="1.3"/>
        <polygon points="26,43 68,66 68,110 26,87" fill="{p['silver']}" fill-opacity="0.06" stroke="{p['silver']}" stroke-width="1.15"/>
        <polygon points="110,43 68,66 68,110 110,87" fill="{p['gold']}" fill-opacity="0.06" stroke="{p['gold']}" stroke-width="1.15"/>
        <!-- Orthographic Inner Wireframe Core -->
        <line x1="68" y1="20" x2="68" y2="110" stroke="{p['gold']}" stroke-opacity="0.4" stroke-width="0.8" stroke-dasharray="2 3"/>
        <polygon points="68,46 84,66 68,86 52,66" fill="{p['gold']}" fill-opacity="0.18" stroke="{p['gold_hi']}" stroke-width="1.1"/>
        <circle cx="68" cy="66" r="3.4" fill="{p['gold_hi']}" class="cad-beat"/>
      </g>
      <text x="68" y="148" text-anchor="middle" class="mono" font-size="8.2" letter-spacing="1.0" fill="{p['ink_dim']}">PROCEDURAL 3D</text>
    '''
    css_iso = """
      @keyframes isoLift { 0%,100%{transform:translateY(0px);} 50%{transform:translateY(-6px);} }
      @keyframes isoSh { 0%,100%{transform:scale(1);opacity:0.75;} 50%{transform:scale(0.84);opacity:0.35;} }
      .iso-edifice { animation: isoLift 4.8s ease-in-out infinite; }
      .iso-sh { transform-origin: 68px 130px; animation: isoSh 4.8s ease-in-out infinite; }
    """

    # Plate IV: Precision Optical Aperture Lens & Geodesic Route
    cad_opt = f'''
      <g transform="translate(68, 60)">
        <circle r="42" stroke="{p['border_gold']}" stroke-width="1" stroke-dasharray="8 4"/>
        <circle r="33" stroke="{p['silver']}" stroke-width="1.1"/>
        <!-- Rotating Precision Iris Blades -->
        <g class="iris-rot">
          <line x1="-18" y1="-26" x2="26" y2="-10" stroke="{p['gold']}" stroke-width="1.2" opacity="0.8"/>
          <line x1="26" y1="-10" x2="10" y2="26" stroke="{p['gold']}" stroke-width="1.2" opacity="0.8"/>
          <line x1="10" y1="26" x2="-26" y2="10" stroke="{p['gold']}" stroke-width="1.2" opacity="0.8"/>
          <line x1="-26" y1="10" x2="-18" y2="-26" stroke="{p['gold']}" stroke-width="1.2" opacity="0.8"/>
          <circle r="14" stroke="{p['gold_hi']}" stroke-width="1.2" fill="{p['gold']}" fill-opacity="0.10"/>
        </g>
        <circle r="3.5" fill="{p['gold_hi']}" class="cad-beat"/>
      </g>
      <!-- Geodesic Film Route Bar -->
      <path d="M22,124 Q48,114 68,124 T114,120" stroke="{p['gold']}" stroke-width="1.4" stroke-dasharray="3 3" fill="none"/>
      <circle cx="22" cy="124" r="2.6" fill="{p['silver']}"/>
      <circle cx="68" cy="124" r="2.6" fill="{p['gold']}"/>
      <circle cx="114" cy="120" r="3.2" fill="{p['gold_hi']}" class="cad-beat"/>
      <text x="68" y="148" text-anchor="middle" class="mono" font-size="8.2" letter-spacing="1.0" fill="{p['ink_dim']}">VISION · OPTICS</text>
    '''
    css_opt = """
      @keyframes irisSpin { 0%{transform:rotate(0deg);} 100%{transform:rotate(360deg);} }
      .iris-rot { animation: irisSpin 24s linear infinite; }
    """

    return {
        f"plate-robotics-{mode}.svg": build_exhibition_plate_svg(
            mode,
            "robotics",
            "PLATE I · 3D ROBOTICS",
            "LIVE 3D ↗",
            "六轴机械臂 & 数字孪生",
            "离线单文件 Three.js 3D 结构演示台",
            "关节运动学驱动 · 爆炸分层 · 实时三轴剖面",
            ["Three.js", "WebGL", "AERO-6X"],
            cad_arm,
            css_arm,
        ),
        f"plate-hpc-{mode}.svg": build_exhibition_plate_svg(
            mode,
            "hpc",
            "PLATE II · HPC & MD",
            "PYTHON · WSL2",
            "分子动力学 & 超算助手",
            "CHARMM-GUI → GROMACS 全流程自动化",
            "西电超算 JSUB 图形化一键作业脚本生成",
            ["Python", "GROMACS", "JSUB"],
            cad_hpc,
        ),
        f"plate-3d-{mode}.svg": build_exhibition_plate_svg(
            mode,
            "3d",
            "PLATE III · PROCEDURAL 3D",
            "TS · ELECTRON",
            "Hollow Manor & 小申桌宠",
            "随机种子程序化生成第一人称 3D 古宅",
            "基于 Electron + Three.js 的轻量 3D 桌面伴侣",
            ["TypeScript", "Electron", "3D"],
            cad_iso,
            css_iso,
        ),
        f"plate-vision-{mode}.svg": build_exhibition_plate_svg(
            mode,
            "vision",
            "PLATE IV · AI & PHOTOGRAPHY",
            "DEMO LIVE ↗",
            "情绪识别教学 & 胶片旅记",
            "FastAPI + OpenCV 实时情绪识别与学情分析",
            "复古胶片摄影日志 + Supabase 互动足迹地图",
            ["FastAPI", "OpenCV", "Supabase"],
            cad_opt,
            css_opt,
        ),
    }


def build_journal_plate_svg(mode: str, data: Dict[str, Any]) -> str:
    """Engraved Editorial Monograph & Live RSS Journal Plate."""
    p = palette(mode)
    posts = data.get("blog_posts") or [
        {"date": "2026-12-17", "title": "Skills over MCP 实战：给 MCP Server 加载 SKILL.md"},
        {"date": "2026-12-15", "title": "CVE-2026-59414 排查：Actuator 路径末尾斜杠授权绕过"},
        {"date": "2026-12-14", "title": "GD32H727 发布后，振动节点还要不要上 STM32H7"},
        {"date": "2026-12-13", "title": "Vite 开发服务器 RCE 漏洞 CVE-2026-140097 加固实录"},
    ]

    rows = []
    for idx, post in enumerate(posts[:4]):
        y = 58 + idx * 36
        title = truncate_display(post.get("title", ""), 430.0, 12.4)
        date_s = post.get("date", "")
        bar_col = p["gold"] if idx == 0 else p["border_gold"]
        rows.append(
            f'<g transform="translate(310, {y})">'
            f'<rect x="0" y="0" width="562" height="30" rx="5" fill="{p["bg0"]}" stroke="{p["rule"]}" stroke-width="1"/>'
            f'<rect x="0" y="6" width="2.6" height="18" rx="1.3" fill="{bar_col}"/>'
            f'<text x="14" y="19" class="mono" font-size="10.2" fill="{p["gold"]}">{escape(date_s)}</text>'
            f'<text x="98" y="19.2" class="sans" font-size="12.2" font-weight="500" fill="{p["ink_mid"]}">{escape(title)}</text>'
            f'<text x="548" y="19" text-anchor="end" class="mono" font-size="11" fill="{p["gold"]}">→</text>'
            f"</g>"
        )
    rows_svg = "\n  ".join(rows)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="218" viewBox="0 0 900 218" fill="none">
  <defs>
    <clipPath id="jn-clip-{mode}"><rect x="1" y="1" width="898" height="216" rx="12"/></clipPath>
    <linearGradient id="jn-bg-{mode}" x1="0" y1="0" x2="900" y2="218" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['card']}"/>
      <stop offset="100%" stop-color="{p['card_hi']}"/>
    </linearGradient>
    <linearGradient id="jn-scan-{mode}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{p['gold']}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{p['gold_hi']}" stop-opacity="0.9"/>
      <stop offset="100%" stop-color="{p['gold']}" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <style><![CDATA[
    .serif {{ font-family: {FONT_SERIF}; }}
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes jnScan {{ 0%{{transform:translateX(-220px);}} 100%{{transform:translateX(920px);}} }}
    .jn-scan {{ animation: jnScan 6.2s linear infinite; }}
  ]]></style>
  <g clip-path="url(#jn-clip-{mode})">
    <rect x="0" y="0" width="900" height="218" fill="url(#jn-bg-{mode})"/>
    <rect class="jn-scan" x="0" y="1" width="220" height="2" fill="url(#jn-scan-{mode})"/>
    {corner_marks(14, 14, 872, 190, p['border_gold'], 8)}

    <!-- Left Monograph Column -->
    <rect x="26" y="24" width="262" height="170" rx="8" fill="{p['bg0']}" stroke="{p['border']}" stroke-width="1"/>
    <text x="44" y="49" class="mono" font-size="9.6" letter-spacing="1.6" fill="{p['gold']}">TECHNICAL JOURNAL</text>
    <text x="44" y="82" class="serif" font-size="21" font-weight="700" fill="{p['ink']}">实战技术笔记</text>
    <line x1="44" y1="94" x2="124" y2="94" stroke="{p['gold']}" stroke-width="1"/>
    <text x="44" y="117" class="sans" font-size="11.8" fill="{p['ink_sub']}">自 2017 年起沉淀 109+ 篇复盘</text>
    <text x="44" y="136" class="sans" font-size="11.8" fill="{p['ink_dim']}">嵌入式 · 安全排查 · AI · 全栈</text>
    <rect x="44" y="152" width="226" height="28" rx="5" fill="{p['gold']}" fill-opacity="0.12" stroke="{p['border_gold']}" stroke-width="0.9"/>
    <text x="157" y="170" text-anchor="middle" class="mono" font-size="10.8" font-weight="600" fill="{p['gold']}">sakura.work.gd  ↗</text>

    <!-- Right RSS Index -->
    <text x="310" y="42" class="mono" font-size="10.2" font-weight="600" letter-spacing="1.4" fill="{p['gold']}">LATEST PUBLICATIONS</text>
    <text x="872" y="42" text-anchor="end" class="mono" font-size="9.5" letter-spacing="0.8" fill="{p['ink_dim']}">AUTO-SYNCED FROM RSS.XML</text>
    {rows_svg}
  </g>
  <rect x="1" y="1" width="898" height="216" rx="12" stroke="{p['border']}" stroke-width="1.1"/>
</svg>
'''


def build_smooth_path(points: List[Tuple[float, float]], y_max: float) -> str:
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
        lo = min(p1[1], p2[1])
        hi = min(y_max, max(p1[1], p2[1]))
        c1y = max(lo, min(hi, c1y))
        c2y = max(lo, min(hi, c2y))
        cmds.append(f"C{c1x:.1f},{c1y:.1f} {c2x:.1f},{c2y:.1f} {p2[0]:.1f},{p2[1]:.1f}")
    return " ".join(cmds)


def build_telemetry_svg(mode: str, data: Dict[str, Any]) -> str:
    """Swiss Chronograph Telemetry Observatory (Chronograph Language Dial + Golden Activity Curve)."""
    p = palette(mode)
    dial_cols = p["dial_colors"]

    public_repos = int(data.get("public_repos", 24))
    stars = int(data.get("stars", 16))
    contribs_year = int(data.get("contributions_year", 113))
    active_days = int(data.get("active_days", 13))
    csdn = data.get("csdn", {})
    csdn_views = int(csdn.get("views", 55660))
    csdn_original = int(csdn.get("original", 100))
    csdn_fans = int(csdn.get("fans", 409))
    updated_date = data.get("updated_date", dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d"))

    # Top Engraved 5-Metric Strip
    metrics = [
        ("REPOSITORIES", f"{public_repos}", "开源项目仓库"),
        ("STARS EARNED", f"{stars}", "累计获赞"),
        ("YEARLY COMMITS", f"{contribs_year}", f"活跃 {active_days} 天"),
        ("CSDN READS", fmt_compact_num(csdn_views), f"{csdn_original} 原创 · {csdn_fans} 粉"),
        ("JOURNAL NOTES", f"{BLOG_BASE_POST_COUNT}+", "独立技术博客"),
    ]
    col_w = 848.0 / len(metrics)
    metric_nodes = []
    for i, (en, val, cn) in enumerate(metrics):
        x = 26.0 + i * col_w
        if i > 0:
            metric_nodes.append(f'<line x1="{x:.1f}" y1="58" x2="{x:.1f}" y2="110" stroke="{p["rule"]}" stroke-width="1"/>')
        metric_nodes.append(
            f'<text x="{x + 16:.1f}" y="66" class="mono" font-size="8.6" letter-spacing="1.2" fill="{p["gold"]}">{escape(en)}</text>'
            f'<text x="{x + 16:.1f}" y="95" class="mono" font-size="22" font-weight="700" fill="{p["ink"]}">{escape(val)}</text>'
            f'<text x="{x + 16:.1f}" y="112" class="sans" font-size="10.2" fill="{p["ink_sub"]}">{escape(cn)}</text>'
        )
    metrics_svg = "\n  ".join(metric_nodes)

    # Bottom-Left: Precision 60-Tick Swiss Chronograph Dial for Top 5 Languages
    top_langs = (data.get("top_langs") or [
        {"name": "Python", "pct": 25.5},
        {"name": "HTML", "pct": 23.3},
        {"name": "TypeScript", "pct": 19.3},
        {"name": "JavaScript", "pct": 16.6},
        {"name": "Java", "pct": 5.8},
    ])[:5]
    total_top5 = sum(float(x.get("pct", 0.0)) for x in top_langs) or 100.0
    radius = 46.0
    circumference = 2.0 * math.pi * radius
    arc_nodes = []
    legend_nodes = []
    offset_acc = 0.0
    for idx, item in enumerate(top_langs):
        pct = float(item.get("pct", 0.0))
        frac = pct / total_top5
        seg_len = max(5.0, circumference * frac - 3.6)
        col = dial_cols[idx % len(dial_cols)]
        raw_name = item.get("name", "Code")
        disp = "HTML / 3D" if raw_name == "HTML" else raw_name

        arc_nodes.append(
            f'<circle cx="116" cy="222" r="{radius:.1f}" fill="none" stroke="{col}" '
            f'stroke-width="8.5" stroke-linecap="butt" '
            f'stroke-dasharray="{seg_len:.2f} {circumference:.2f}" '
            f'stroke-dashoffset="{-offset_acc:.2f}" transform="rotate(-90 116 222)"/>'
        )
        offset_acc += circumference * frac

        ly = 183 + idx * 21
        legend_nodes.append(
            f'<rect x="202" y="{ly - 8}" width="8" height="8" rx="1.5" fill="{col}"/>'
            f'<text x="218" y="{ly}" class="sans" font-size="11.6" font-weight="500" fill="{p["ink_mid"]}">{escape(disp)}</text>'
            f'<text x="418" y="{ly}" text-anchor="end" class="mono" font-size="11.0" font-weight="600" fill="{p["gold"]}">{pct:.1f}%</text>'
        )
    arcs_svg = "\n    ".join(arc_nodes)
    legend_svg = "\n    ".join(legend_nodes)
    dial_ticks = build_compass_ticks(116, 222, 60, 48, p["gold"], p["border"])

    # Bottom-Right: Calibrated Oscilloscope 12-Month Golden Activity Curve
    series = (data.get("monthly_series") or [])[-12:]
    if not series:
        series = [{"month": f"2026-{m:02d}", "count": c} for m, c in enumerate([23, 0, 0, 0, 12, 0, 0, 0, 0, 59, 10, 6], 1)]
    max_val = max((int(m.get("count", 0)) for m in series), default=1) or 1
    peak_entry = max(series, key=lambda m: int(m.get("count", 0)))
    peak_label = f"PEAK {peak_entry['month'][5:]}M · {peak_entry['count']}"

    gx0, gx1 = 480.0, 852.0
    gy_top, gy_bot = 188.0, 266.0
    step_x = (gx1 - gx0) / max(1, len(series) - 1)
    pts: List[Tuple[float, float]] = []
    for i, m in enumerate(series):
        px = gx0 + i * step_x
        val = int(m.get("count", 0))
        norm = math.sqrt(val / max_val) if val > 0 else 0.0
        py = gy_bot - norm * (gy_bot - gy_top)
        pts.append((px, py))

    curve_d = build_smooth_path(pts, gy_bot)
    area_d = f"{curve_d} L{pts[-1][0]:.1f},{gy_bot:.1f} L{pts[0][0]:.1f},{gy_bot:.1f} Z"

    wave_nodes = []
    for (px, py), m in zip(pts, series):
        if int(m.get("count", 0)) > 0:
            wave_nodes.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.0" fill="{p["bg0"]}" stroke="{p["gold"]}" stroke-width="1.6"/>'
            )
        wave_nodes.append(
            f'<text x="{px:.1f}" y="284" text-anchor="middle" class="mono" font-size="9.0" fill="{p["ink_dim"]}">{escape(m["month"][5:])}</text>'
        )
    wave_markers_svg = "\n    ".join(wave_nodes)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="320" viewBox="0 0 900 320" fill="none">
  <defs>
    <linearGradient id="tel-bg-{mode}" x1="0" y1="0" x2="900" y2="320" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['card']}"/>
      <stop offset="100%" stop-color="{p['card_hi']}"/>
    </linearGradient>
    <linearGradient id="gold-wave-{mode}" x1="480" y1="0" x2="852" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['silver']}"/>
      <stop offset="50%" stop-color="{p['gold']}"/>
      <stop offset="100%" stop-color="{p['gold_hi']}"/>
    </linearGradient>
    <linearGradient id="gold-area-{mode}" x1="0" y1="188" x2="0" y2="268" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['gold']}" stop-opacity="0.28"/>
      <stop offset="100%" stop-color="{p['gold']}" stop-opacity="0"/>
    </linearGradient>
    <radialGradient id="orb-gold-{mode}" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{p['gold_hi']}" stop-opacity="0.95"/>
      <stop offset="100%" stop-color="{p['gold']}" stop-opacity="0"/>
    </radialGradient>
    <path id="tel-curve-{mode}" d="{curve_d}"/>
  </defs>
  <style><![CDATA[
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes dialSpin {{ 0%{{transform:rotate(0deg);}} 100%{{transform:rotate(360deg);}} }}
    @keyframes waveFlow {{ 0%{{stroke-dashoffset:620;}} 100%{{stroke-dashoffset:0;}} }}
    .chrono-rot {{ transform-origin: 116px 222px; animation: dialSpin 45s linear infinite; }}
    .wave-glint {{ stroke-dasharray: 70 550; animation: waveFlow 5.4s linear infinite; }}
  ]]></style>

  <rect x="1" y="1" width="898" height="318" rx="12" fill="url(#tel-bg-{mode})" stroke="{p['border']}" stroke-width="1.1"/>
  {corner_marks(14, 14, 872, 292, p['border_gold'], 8)}

  <!-- Header -->
  <text x="28" y="32" class="mono" font-size="10.5" font-weight="700" letter-spacing="1.6" fill="{p['gold']}">OBSERVATORY TELEMETRY</text>
  <text x="218" y="32" class="sans" font-size="11.5" fill="{p['ink_sub']}">多平台实时开发与创作概览</text>
  <text x="872" y="32" text-anchor="end" class="mono" font-size="9.8" letter-spacing="0.8" fill="{p['ink_dim']}">SYNCED {escape(updated_date)} UTC+8</text>

  <!-- Top Engraved 5-Metric Strip -->
  <rect x="26" y="46" width="848" height="78" rx="8" fill="{p['bg0']}" stroke="{p['border']}" stroke-width="1"/>
  {metrics_svg}

  <!-- Bottom-Left: Swiss Chronograph Language Dial -->
  <rect x="26" y="138" width="416" height="158" rx="8" fill="{p['bg0']}" stroke="{p['border']}" stroke-width="1"/>
  <text x="44" y="160" class="mono" font-size="9.8" font-weight="700" letter-spacing="1.4" fill="{p['gold']}">LANGUAGE DIAL</text>
  <text x="422" y="160" text-anchor="end" class="sans" font-size="10.4" fill="{p['ink_dim']}">原创项目语言构成</text>

  <g class="chrono-rot">
    {dial_ticks}
  </g>
  <circle cx="116" cy="222" r="{radius:.1f}" fill="none" stroke="{p['rule']}" stroke-width="8.5"/>
  <g>{arcs_svg}</g>
  <text x="116" y="220" text-anchor="middle" class="mono" font-size="15.5" font-weight="700" fill="{p['ink']}">5+</text>
  <text x="116" y="234" text-anchor="middle" class="mono" font-size="8.0" letter-spacing="1.2" fill="{p['gold']}">STACKS</text>
  <g>{legend_svg}</g>

  <!-- Bottom-Right: Calibrated 12-Month Golden Oscilloscope -->
  <rect x="458" y="138" width="416" height="158" rx="8" fill="{p['bg0']}" stroke="{p['border']}" stroke-width="1"/>
  <text x="476" y="160" class="mono" font-size="9.8" font-weight="700" letter-spacing="1.4" fill="{p['gold']}">ACTIVITY TRACE</text>
  <rect x="760" y="147" width="98" height="19" rx="4" fill="{p['gold']}" fill-opacity="0.12" stroke="{p['border_gold']}" stroke-width="0.8"/>
  <text x="809" y="159.5" text-anchor="middle" class="mono" font-size="9.0" font-weight="700" fill="{p['gold']}">{escape(peak_label)}</text>

  <line x1="478" y1="188" x2="854" y2="188" stroke="{p['rule']}" stroke-width="0.9" stroke-dasharray="3 4"/>
  <line x1="478" y1="227" x2="854" y2="227" stroke="{p['rule']}" stroke-width="0.9" stroke-dasharray="3 4"/>
  <line x1="478" y1="266" x2="854" y2="266" stroke="{p['border']}" stroke-width="1"/>

  <path d="{area_d}" fill="url(#gold-area-{mode})"/>
  <path d="{curve_d}" stroke="url(#gold-wave-{mode})" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>
  <path class="wave-glint" d="{curve_d}" stroke="{p['gold_hi']}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" fill="none" opacity="0.85"/>
  <g>{wave_markers_svg}</g>
  <g>
    <circle cx="0" cy="0" r="8.5" fill="url(#orb-gold-{mode})"/>
    <circle cx="0" cy="0" r="3.0" fill="{p['gold_hi']}"/>
    <animateMotion dur="7.2s" repeatCount="indefinite">
      <mpath href="#tel-curve-{mode}"/>
    </animateMotion>
  </g>
</svg>
'''


def build_divider_svg(mode: str) -> str:
    p = palette(mode)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="24" viewBox="0 0 900 24" fill="none">
  <defs>
    <linearGradient id="dv-l-{mode}" x1="20" y1="12" x2="880" y2="12" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['border']}" stop-opacity="0"/>
      <stop offset="25%" stop-color="{p['border_gold']}" stop-opacity="0.7"/>
      <stop offset="50%" stop-color="{p['gold']}" stop-opacity="0.95"/>
      <stop offset="75%" stop-color="{p['border_gold']}" stop-opacity="0.7"/>
      <stop offset="100%" stop-color="{p['border']}" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="dv-b-{mode}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{p['gold']}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{p['gold_hi']}" stop-opacity="1"/>
      <stop offset="100%" stop-color="{p['gold']}" stop-opacity="0"/>
    </linearGradient>
    <clipPath id="dv-c-{mode}"><rect x="20" y="9" width="860" height="6"/></clipPath>
  </defs>
  <style><![CDATA[
    @keyframes dvScan {{ 0%{{transform:translateX(-160px);}} 100%{{transform:translateX(920px);}} }}
    .dv-scan {{ animation: dvScan 5.2s cubic-bezier(0.4,0,0.2,1) infinite; }}
  ]]></style>
  <line x1="20" y1="12" x2="880" y2="12" stroke="url(#dv-l-{mode})" stroke-width="1"/>
  <g clip-path="url(#dv-c-{mode})">
    <rect class="dv-scan" x="0" y="11.2" width="160" height="1.6" fill="url(#dv-b-{mode})"/>
  </g>
  <polygon points="450,5.5 456.5,12 450,18.5 443.5,12" fill="{p['page']}" stroke="{p['gold']}" stroke-width="1.2"/>
  <circle cx="450" cy="12" r="1.8" fill="{p['gold_hi']}"/>
</svg>
'''


def build_footer_svg(mode: str) -> str:
    p = palette(mode)
    ft_petals = build_falling_petals(
        mode,
        [
            (126, 9.2, -1.8, 0.85, 0),
            (284, 11.4, -5.6, 0.72, 2),
            (462, 10.0, -3.2, 0.80, 1),
            (658, 12.0, -7.4, 0.76, 0),
            (814, 9.6, -4.1, 0.88, 1),
        ],
        136.0,
        p,
        "ft",
    )
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="112" viewBox="0 0 900 112" fill="none">
  <defs>
    <clipPath id="ft-clip-{mode}"><rect x="1" y="1" width="898" height="110" rx="12"/></clipPath>
    <linearGradient id="ft-bg-{mode}" x1="0" y1="0" x2="900" y2="112" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['bg0']}"/>
      <stop offset="50%" stop-color="{p['bg1']}"/>
      <stop offset="100%" stop-color="{p['bg2']}"/>
    </linearGradient>
    <linearGradient id="ft-gold-{mode}" x1="250" y1="0" x2="650" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['ink']}"/>
      <stop offset="50%" stop-color="{p['gold']}"/>
      <stop offset="100%" stop-color="{p['ink']}"/>
    </linearGradient>
  </defs>
  <style><![CDATA[
    .serif {{ font-family: {FONT_SERIF}; }}
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes ftRotA {{ 0%{{transform:rotate(0deg);}} 100%{{transform:rotate(360deg);}} }}
    @keyframes ftRotB {{ 0%{{transform:rotate(360deg);}} 100%{{transform:rotate(0deg);}} }}
    @keyframes ftFallA {{
      0% {{ transform: translate(0px, 0px) rotate(0deg); opacity: 0; }}
      15% {{ opacity: 0.85; }}
      85% {{ opacity: 0.72; }}
      100% {{ transform: translate(-52px, 136px) rotate(190deg); opacity: 0; }}
    }}
    @keyframes ftFallB {{
      0% {{ transform: translate(0px, 0px) rotate(15deg); opacity: 0; }}
      15% {{ opacity: 0.82; }}
      85% {{ opacity: 0.68; }}
      100% {{ transform: translate(-64px, 136px) rotate(-180deg); opacity: 0; }}
    }}
    .ft-arc-a {{ transform-origin: 450px 320px; animation: ftRotA 90s linear infinite; }}
    .ft-arc-b {{ transform-origin: 450px 320px; animation: ftRotB 120s linear infinite; }}
    .ft-pa {{ animation: ftFallA 9.6s linear infinite; }}
    .ft-pb {{ animation: ftFallB 11.2s linear infinite; }}
  ]]></style>
  <g clip-path="url(#ft-clip-{mode})">
    <rect x="0" y="0" width="900" height="112" fill="url(#ft-bg-{mode})"/>
    <!-- Slow Rotating Celestial Horizon Arcs -->
    <circle class="ft-arc-a" cx="450" cy="320" r="286" stroke="{p['border_gold']}" stroke-width="1" stroke-dasharray="28 14 6 14" opacity="0.55"/>
    <circle class="ft-arc-b" cx="450" cy="320" r="256" stroke="{p['gold']}" stroke-width="0.9" stroke-dasharray="16 20" opacity="0.38"/>
    <g>{ft_petals}</g>
    {corner_marks(14, 14, 872, 84, p['border_gold'], 7)}

    <text x="450" y="48" text-anchor="middle" class="sans" font-size="17.5" font-weight="700" letter-spacing="3.8" fill="url(#ft-gold-{mode})">KEEP CODING  ·  KEEP CURIOUS</text>
    <text x="450" y="76" text-anchor="middle" class="mono" font-size="10.5" letter-spacing="1.0" fill="{p['ink_sub']}">sakurajh.xyz   ·   sakura.work.gd   ·   1853525104@qq.com</text>
    <text x="450" y="95" text-anchor="middle" class="mono" font-size="8.8" letter-spacing="1.4" fill="{p['ink_dim']}">AUTO-REFRESHED DAILY VIA GITHUB ACTIONS</text>
  </g>
  <rect x="1" y="1" width="898" height="110" rx="12" stroke="{p['border']}" stroke-width="1.1"/>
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
        f'  <sub><code>{escape(p["date"])}</code> &nbsp;—&nbsp; <a href="{escape(p["link"])}"><b>{escape(p["title"])}</b></a></sub><br/>'
        for p in posts[:4]
    ]
    replacement = f"{start_tag}\n" + "\n".join(lines) + f"\n  {end_tag}"
    new_text = re.sub(
        re.escape(start_tag) + r"[\s\S]*?" + re.escape(end_tag),
        lambda _: replacement,
        text,
        count=1,
    )
    if new_text != text:
        README_PATH.write_text(new_text, encoding="utf-8")
        print("[ok] Updated README blog posts block")


def sync_readme_asset_versions(asset_hash: str) -> None:
    """Use versioned raw.githubusercontent.com URLs so GitHub Camo & browser caches bust immediately."""
    if not README_PATH.exists():
        return
    text = README_PATH.read_text(encoding="utf-8")
    raw_prefix = f"https://raw.githubusercontent.com/{USERNAME}/{USERNAME}/main/assets/"
    new_text = re.sub(
        r"(?:\./assets/|https://raw\.githubusercontent\.com/sakurajh/sakurajh/main/assets/)([a-zA-Z0-9_-]+\.svg)(?:\?v=[a-zA-Z0-9]+)?",
        rf"{raw_prefix}\1?v={asset_hash}",
        text,
    )
    if new_text != text:
        README_PATH.write_text(new_text, encoding="utf-8")
        print(f"[ok] Updated README SVG URLs to raw + ?v={asset_hash}")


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

    outputs: Dict[str, str] = {}
    for mode in ("dark", "light"):
        outputs[f"hero-{mode}.svg"] = build_hero_svg(mode, data)
        outputs.update(build_nav_plates(mode, data))
        outputs.update(build_exhibition_plates(mode))
        outputs[f"journal-{mode}.svg"] = build_journal_plate_svg(mode, data)
        outputs[f"telemetry-{mode}.svg"] = build_telemetry_svg(mode, data)
        outputs[f"divider-{mode}.svg"] = build_divider_svg(mode)
        outputs[f"footer-{mode}.svg"] = build_footer_svg(mode)

    hasher = hashlib.sha256()
    for filename in sorted(outputs.keys()):
        svg_content = outputs[filename]
        (ASSETS_DIR / filename).write_text(svg_content, encoding="utf-8")
        hasher.update(svg_content.encode("utf-8"))
    asset_hash = hasher.hexdigest()[:8]

    sync_readme_blog_posts(posts)
    sync_readme_asset_versions(asset_hash)
    print(f"[ok] Generated {len(outputs)} minimalist titanium & glacier SVGs in {ASSETS_DIR} (v={asset_hash})")
    print(
        f"[ok] Stats: repos={data.get('public_repos')}, stars={data.get('stars')}, "
        f"contribs_year={data.get('contributions_year')}, csdn_views={csdn.get('views')}, "
        f"blog_posts={len(posts)}"
    )


if __name__ == "__main__":
    main()
