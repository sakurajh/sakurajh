#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate warm, seamless, handcrafted minimalist SVGs and sync blog RSS posts for sakurajh."""
from __future__ import annotations

import datetime as dt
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

# Restrained, film/editorial muted palette (zero neon RGB)
LANG_COLORS_DARK: Dict[str, str] = {
    "Python": "#6ea8d8",
    "HTML": "#e892af",
    "TypeScript": "#8f9ce6",
    "JavaScript": "#e2bd6b",
    "Java": "#dc8c64",
    "C": "#73bfa0",
    "C#": "#b196db",
    "SQL": "#78a6c8",
}
LANG_COLORS_LIGHT: Dict[str, str] = {
    "Python": "#3b7cb8",
    "HTML": "#d65a7e",
    "TypeScript": "#5865c4",
    "JavaScript": "#c7922e",
    "Java": "#c4683b",
    "C": "#3f9674",
    "C#": "#7d5cb8",
    "SQL": "#467aa6",
}

FONT_SANS = (
    "-apple-system, BlinkMacSystemFont, 'PingFang SC', 'Hiragino Sans GB', "
    "'Microsoft YaHei', 'Segoe UI', Helvetica, Arial, sans-serif"
)
FONT_SERIF = (
    "'Georgia', 'Songti SC', 'STSong', 'Noto Serif CJK SC', 'Times New Roman', serif"
)
FONT_MONO = (
    "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace"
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


def theme(mode: str) -> Dict[str, str]:
    if mode == "dark":
        return {
            "page": "#0d1117",
            "surface": "#161b22",
            "ink": "#e6edf3",
            "ink_sub": "#b1bac4",
            "ink_muted": "#8b949e",
            "ink_dim": "#6e7681",
            "rule": "#262c36",
            "rule_soft": "#1f242c",
            "sakura": "#f29cb8",
            "sakura_soft": "#f7c6d7",
            "amber": "#e6b86a",
            "sage": "#6ec89b",
            "window_sky0": "#131926",
            "window_sky1": "#231d2d",
            "desk_stroke": "#9aa4b2",
            "desk_fill": "#151a22",
            "laptop_screen": "#1c2330",
            "lamp_glow": "#f3c77c",
            "lamp_opacity": "0.11",
            "steam": "#cbd5e1",
            "twig": "#8c7484",
        }
    return {
        "page": "#ffffff",
        "surface": "#f6f8fa",
        "ink": "#1f2328",
        "ink_sub": "#424a53",
        "ink_muted": "#656d76",
        "ink_dim": "#8c959f",
        "rule": "#d8dee4",
        "rule_soft": "#eaeef2",
        "sakura": "#d65a7e",
        "sakura_soft": "#f4a7be",
        "amber": "#c8872a",
        "sage": "#2f8f63",
        "window_sky0": "#fdf4f7",
        "window_sky1": "#f2f6fc",
        "desk_stroke": "#57606a",
        "desk_fill": "#fafbfc",
        "laptop_screen": "#f0f4f8",
        "lamp_glow": "#f5be62",
        "lamp_opacity": "0.18",
        "steam": "#6e7781",
        "twig": "#7d606c",
    }


def build_hero_svg(mode: str, data: Dict[str, Any]) -> str:
    """Seamless GitHub-blended handcrafted studio desk & gentle sakura illustration."""
    t = theme(mode)

    # Just 5 delicate, slow, airy sakura petals (natural, never noisy)
    petals = [
        (606, 10.5, -1.5, 0.85),
        (672, 13.0, -5.8, 0.65),
        (736, 11.4, -3.2, 0.78),
        (792, 14.2, -9.1, 0.62),
        (560, 12.6, -7.4, 0.58),
    ]
    petal_nodes = []
    for i, (px, dur, delay, sc) in enumerate(petals):
        cls = "petal-a" if i % 2 == 0 else "petal-b"
        petal_nodes.append(
            f'<g transform="translate({px}, 28)">'
            f'<g class="{cls}" style="animation-duration:{dur:.1f}s;animation-delay:{delay:.1f}s;">'
            f'<path d="M0,-5.5 C3.2,-5 5,-1.4 3.4,2.8 C2.2,5.2 0.8,5.8 0,3.8 '
            f'C-0.8,5.8 -2.2,5.2 -3.4,2.8 C-5,-1.4 -3.2,-5 0,-5.5 Z" '
            f'fill="{t["sakura"]}" opacity="0.72" transform="scale({sc:.2f})"/>'
            f"</g></g>"
        )
    petals_svg = "\n      ".join(petal_nodes)

    # Moon for dark mode, soft sun for light mode inside the arched window
    celestial = (
        f'<path d="M746,56 A11,11 0 1,0 759,70 A8.5,8.5 0 1,1 746,56 Z" fill="{t["amber"]}" opacity="0.82"/>'
        f'<circle cx="634" cy="64" r="1.2" fill="{t["ink_sub"]}" class="tw"/>'
        f'<circle cx="688" cy="48" r="1.0" fill="{t["sakura_soft"]}" class="tw" style="animation-delay:1.4s;"/>'
        f'<circle cx="718" cy="84" r="1.1" fill="{t["ink_sub"]}" class="tw" style="animation-delay:2.6s;"/>'
        if mode == "dark"
        else f'<circle cx="748" cy="64" r="12" fill="{t["amber"]}" opacity="0.22"/>'
        f'<circle cx="748" cy="64" r="7" fill="{t["amber"]}" opacity="0.45"/>'
        f'<path d="M626,76 Q640,68 654,75 Q664,71 674,77" stroke="{t["sakura_soft"]}" stroke-width="1.6" stroke-linecap="round" opacity="0.75"/>'
    )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="880" height="252" viewBox="0 0 880 252" fill="none">
  <defs>
    <clipPath id="win-clip-{mode}">
      <path d="M582,166 V94 A96,68 0 0 1 774,94 V166 Z"/>
    </clipPath>
    <linearGradient id="win-sky-{mode}" x1="678" y1="26" x2="678" y2="166" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{t['window_sky0']}"/>
      <stop offset="100%" stop-color="{t['window_sky1']}"/>
    </linearGradient>
    <linearGradient id="lamp-cone-{mode}" x1="560" y1="126" x2="594" y2="210" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{t['lamp_glow']}" stop-opacity="{t['lamp_opacity']}"/>
      <stop offset="100%" stop-color="{t['lamp_glow']}" stop-opacity="0"/>
    </linearGradient>
  </defs>

  <style><![CDATA[
    .sans {{ font-family: {FONT_SANS}; }}
    .serif {{ font-family: {FONT_SERIF}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes drawBrush {{
      0% {{ stroke-dashoffset: 160; }}
      35%, 100% {{ stroke-dashoffset: 0; }}
    }}
    @keyframes swayTwig {{
      0%, 100% {{ transform: rotate(0deg); }}
      50% {{ transform: rotate(2.8deg); }}
    }}
    @keyframes steamRise {{
      0% {{ transform: translateY(4px); opacity: 0; }}
      30% {{ opacity: 0.65; }}
      80% {{ opacity: 0.25; }}
      100% {{ transform: translateY(-16px); opacity: 0; }}
    }}
    @keyframes petalA {{
      0% {{ transform: translate(0px, 0px) rotate(0deg); opacity: 0; }}
      12% {{ opacity: 0.85; }}
      82% {{ opacity: 0.65; }}
      100% {{ transform: translate(-52px, 148px) rotate(220deg); opacity: 0; }}
    }}
    @keyframes petalB {{
      0% {{ transform: translate(0px, 0px) rotate(18deg); opacity: 0; }}
      15% {{ opacity: 0.8; }}
      82% {{ opacity: 0.6; }}
      100% {{ transform: translate(-64px, 148px) rotate(-190deg); opacity: 0; }}
    }}
    @keyframes caretBlink {{
      0%, 49% {{ opacity: 0.9; }}
      50%, 100% {{ opacity: 0.15; }}
    }}
    @keyframes breathe {{
      0%, 100% {{ opacity: 0.45; }}
      50% {{ opacity: 1; }}
    }}
    .brush-line {{ stroke-dasharray: 160; animation: drawBrush 3.2s ease-out forwards; }}
    .twig-sway {{ transform-origin: 808px 180px; animation: swayTwig 6.2s ease-in-out infinite; }}
    .steam-1 {{ animation: steamRise 3.2s ease-in-out infinite; }}
    .steam-2 {{ animation: steamRise 3.2s ease-in-out -1.1s infinite; }}
    .steam-3 {{ animation: steamRise 3.2s ease-in-out -2.2s infinite; }}
    .petal-a {{ animation: petalA 11s linear infinite; }}
    .petal-b {{ animation: petalB 13s linear infinite; }}
    .caret {{ animation: caretBlink 1.15s step-end infinite; }}
    .tw {{ animation: breathe 3.6s ease-in-out infinite; }}
  ]]></style>

  <!-- Seamless Page Background (no chunky card border) -->
  <rect x="0" y="0" width="880" height="252" fill="{t['page']}"/>

  <!-- LEFT: Warm Human Editorial Intro -->
  <text x="8" y="42" class="mono" font-size="11.5" letter-spacing="0.4" fill="{t['ink_dim']}">xi'an · utc+8 · since 2017</text>

  <text x="8" y="96" class="sans" font-size="40" font-weight="700" letter-spacing="-0.8" fill="{t['ink']}">Hi, 我是小赵</text>
  <text x="260" y="94" class="mono" font-size="17" font-weight="500" fill="{t['sakura']}">@sakurajh</text>

  <!-- Hand-drawn brush underline precisely beneath 小赵 -->
  <path class="brush-line" d="M154,107 C184,103.5 214,103.5 242,108" stroke="{t['sakura']}" stroke-width="2.6" stroke-linecap="round" opacity="0.82"/>

  <text x="8" y="144" class="sans" font-size="15.2" fill="{t['ink_sub']}">平时写点趁手的小工具，折腾 3D 交互、超算脚本和电路板。</text>
  <text x="8" y="172" class="serif" font-size="14.2" font-style="italic" fill="{t['ink_muted']}">「不必仰望别人，自己亦是风景」</text>

  <!-- Quiet living note line -->
  <circle cx="14" cy="212" r="3.4" fill="{t['sage']}" class="tw"/>
  <text x="26" y="216" class="sans" font-size="12.5" fill="{t['ink_dim']}">最近在做：Three.js 机械臂演示 · 分子动力学流程工具 · 独立技术笔记</text>

  <!-- RIGHT: Handcrafted Cozy Desk & Arched Window Illustration -->
  <g>
    <!-- Soft Arched Window -->
    <path d="M582,166 V94 A96,68 0 0 1 774,94 V166 Z" fill="url(#win-sky-{mode})" stroke="{t['rule']}" stroke-width="1.3"/>
    <g clip-path="url(#win-clip-{mode})">
      {celestial}
      <!-- Distant quiet roof/hill horizon outside window -->
      <path d="M578,150 Q636,134 694,146 T780,142 L780,170 L578,170 Z" fill="{t['surface']}" opacity="0.85"/>
      <!-- Slow drifting petals past the window -->
      {petals_svg}
    </g>
    <!-- Delicate Window Mullions -->
    <line x1="678" y1="27" x2="678" y2="166" stroke="{t['rule']}" stroke-width="1.1"/>
    <line x1="582" y1="116" x2="774" y2="116" stroke="{t['rule']}" stroke-width="1.1"/>
    <!-- Window Sill -->
    <line x1="570" y1="166" x2="786" y2="166" stroke="{t['desk_stroke']}" stroke-width="1.5" stroke-linecap="round"/>

    <!-- Warm Desk Lamp (Left of Desk) -->
    <polygon points="558,128 532,210 622,210 578,128" fill="url(#lamp-cone-{mode})"/>
    <path d="M544,210 L544,198 L534,158 L556,126" stroke="{t['desk_stroke']}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>
    <path d="M546,124 L574,116 L580,130 L552,134 Z" fill="{t['desk_fill']}" stroke="{t['desk_stroke']}" stroke-width="1.5" stroke-linejoin="round"/>
    <circle cx="566" cy="130" r="3" fill="{t['amber']}" opacity="0.9"/>
    <line x1="534" y1="210" x2="558" y2="210" stroke="{t['desk_stroke']}" stroke-width="2" stroke-linecap="round"/>

    <!-- Minimal Open Laptop on Desk -->
    <rect x="614" y="150" width="96" height="54" rx="5" fill="{t['laptop_screen']}" stroke="{t['desk_stroke']}" stroke-width="1.5"/>
    <!-- Tiny Code Lines + Blinking Cursor on Screen -->
    <line x1="626" y1="164" x2="652" y2="164" stroke="{t['sakura']}" stroke-width="2" stroke-linecap="round"/>
    <line x1="658" y1="164" x2="682" y2="164" stroke="{t['ink_dim']}" stroke-width="2" stroke-linecap="round"/>
    <line x1="632" y1="174" x2="672" y2="174" stroke="{t['ink_muted']}" stroke-width="2" stroke-linecap="round"/>
    <line x1="632" y1="184" x2="660" y2="184" stroke="{t['sage']}" stroke-width="2" stroke-linecap="round"/>
    <rect class="caret" x="665" y="180.5" width="4.5" height="7" rx="1" fill="{t['sakura']}"/>
    <!-- Laptop Base -->
    <path d="M604,204 H720 L714,210 H610 Z" fill="{t['desk_fill']}" stroke="{t['desk_stroke']}" stroke-width="1.5" stroke-linejoin="round"/>

    <!-- Warm Ceramic Coffee Mug + Rising Steam -->
    <g>
      <path class="steam-1" d="M746,184 Q743,178 747,172" stroke="{t['steam']}" stroke-width="1.3" stroke-linecap="round"/>
      <path class="steam-2" d="M752,182 Q755,176 751,170" stroke="{t['steam']}" stroke-width="1.3" stroke-linecap="round"/>
      <path class="steam-3" d="M758,184 Q755,178 759,173" stroke="{t['steam']}" stroke-width="1.2" stroke-linecap="round"/>
      <path d="M740,189 H764 V206 A4,4 0 0 1 760,210 H744 A4,4 0 0 1 740,206 Z" fill="{t['desk_fill']}" stroke="{t['desk_stroke']}" stroke-width="1.5"/>
      <path d="M764,193 C771,193 771,204 764,204" stroke="{t['desk_stroke']}" stroke-width="1.5" fill="none"/>
    </g>

    <!-- Ceramic Vase + Gently Swaying Sakura Twig -->
    <g class="twig-sway">
      <path d="M808,180 C812,158 824,142 842,126" stroke="{t['twig']}" stroke-width="1.8" stroke-linecap="round"/>
      <path d="M816,158 C806,148 800,144 794,138" stroke="{t['twig']}" stroke-width="1.4" stroke-linecap="round"/>
      <!-- Soft Sakura Blossoms on the Twig -->
      <circle cx="842" cy="126" r="5" fill="{t['sakura']}" opacity="0.88"/>
      <circle cx="842" cy="126" r="1.6" fill="{t['amber']}"/>
      <circle cx="826" cy="142" r="4.2" fill="{t['sakura_soft']}" opacity="0.9"/>
      <circle cx="826" cy="142" r="1.3" fill="{t['amber']}"/>
      <circle cx="794" cy="138" r="4.4" fill="{t['sakura']}" opacity="0.85"/>
      <circle cx="794" cy="138" r="1.4" fill="{t['amber']}"/>
    </g>
    <path d="M801,180 H815 L819,206 A4,4 0 0 1 815,210 H801 A4,4 0 0 1 797,206 Z" fill="{t['surface']}" stroke="{t['desk_stroke']}" stroke-width="1.5"/>

    <!-- Clean Desk Horizon Line -->
    <line x1="518" y1="210" x2="866" y2="210" stroke="{t['rule']}" stroke-width="1.4" stroke-linecap="round"/>
  </g>

  <!-- Subtle Hairline Bottom Rule separating Hero from Markdown -->
  <line x1="8" y1="246" x2="872" y2="246" stroke="{t['rule_soft']}" stroke-width="1"/>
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


def build_stats_svg(mode: str, data: Dict[str, Any]) -> str:
    """Tufte-inspired seamless editorial data strip (no chunky box, GitHub-native language bar + quiet sparkline)."""
    t = theme(mode)
    lang_palette = LANG_COLORS_DARK if mode == "dark" else LANG_COLORS_LIGHT

    public_repos = int(data.get("public_repos", 24))
    stars = int(data.get("stars", 16))
    contribs_year = int(data.get("contributions_year", 111))
    csdn = data.get("csdn", {})
    csdn_views = fmt_compact_num(int(csdn.get("views", 55660)))
    csdn_original = int(csdn.get("original", 100))
    csdn_fans = int(csdn.get("fans", 409))
    updated_date = data.get("updated_date", dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d"))

    # Top 5 quiet editorial numbers (no boxes, just crisp typographic alignment)
    stats_items = [
        (f"{public_repos}", "公开仓库"),
        (f"{stars}", "累计 Stars"),
        (f"{contribs_year}", "近一年提交"),
        (f"{csdn_views}", f"CSDN 阅读 · {csdn_original} 原创 / {csdn_fans} 粉"),
        (f"{BLOG_BASE_POST_COUNT}+", "独立技术博客"),
    ]
    stat_x = [12, 134, 266, 412, 720]
    stat_nodes = []
    for x, (val, label) in zip(stat_x, stats_items):
        stat_nodes.append(
            f'<text x="{x}" y="40" class="mono" font-size="22" font-weight="700" fill="{t["ink"]}">{escape(val)}</text>'
            f'<text x="{x}" y="58" class="sans" font-size="11.2" fill="{t["ink_muted"]}">{escape(label)}</text>'
        )
    stats_svg = "\n  ".join(stat_nodes)

    # Bottom-Left: GitHub-native single stacked language bar (clean & understated!)
    top_langs = (data.get("top_langs") or [
        {"name": "Python", "pct": 25.5},
        {"name": "HTML", "pct": 23.3},
        {"name": "TypeScript", "pct": 19.3},
        {"name": "JavaScript", "pct": 16.6},
        {"name": "Java", "pct": 5.8},
    ])[:5]
    total_pct = sum(float(x.get("pct", 0.0)) for x in top_langs) or 100.0
    bar_x0 = 12.0
    bar_w = 396.0
    seg_nodes = []
    leg_nodes = []
    cx = bar_x0
    for idx, item in enumerate(top_langs):
        raw_name = item.get("name", "Code")
        disp = "HTML/3D" if raw_name == "HTML" else raw_name
        pct = float(item.get("pct", 0.0))
        col = lang_palette.get(raw_name, t["sakura"])
        sw = bar_w * (pct / total_pct)
        gap = 2.0 if idx < len(top_langs) - 1 else 0.0
        seg_nodes.append(
            f'<rect x="{cx:.1f}" y="106" width="{max(4.0, sw - gap):.1f}" height="8" rx="1.5" fill="{col}"/>'
        )
        cx += sw

        # Two clean rows of legend items underneath (3 on row 1, 2 on row 2)
        row = 0 if idx < 3 else 1
        col_i = idx if idx < 3 else idx - 3
        lx = 12 + col_i * 134
        ly = 134 + row * 20
        leg_nodes.append(
            f'<circle cx="{lx + 4}" cy="{ly - 3.5}" r="3.6" fill="{col}"/>'
            f'<text x="{lx + 13}" y="{ly}" class="sans" font-size="11.2" fill="{t["ink_sub"]}">{escape(disp)}</text>'
            f'<text x="{lx + 114}" y="{ly}" text-anchor="end" class="mono" font-size="10.6" fill="{t["ink_dim"]}">{pct:.1f}%</text>'
        )
    segs_svg = "\n    ".join(seg_nodes)
    legs_svg = "\n    ".join(leg_nodes)

    # Bottom-Right: Clean Tufte-style 12-month sparkline
    series = (data.get("monthly_series") or [])[-12:]
    if not series:
        series = [{"month": f"2026-{m:02d}", "count": c} for m, c in enumerate([23, 0, 0, 0, 12, 0, 0, 0, 0, 59, 10, 6], 1)]
    max_val = max((int(m.get("count", 0)) for m in series), default=1) or 1
    peak_entry = max(series, key=lambda m: int(m.get("count", 0)))
    peak_text = f"最高 {int(peak_entry['month'][5:])}月 · {peak_entry['count']} 次"

    gx0, gx1 = 456.0, 864.0
    gy_top, gy_bot = 98.0, 142.0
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
    last_x, last_y = pts[-1]

    month_ticks = []
    for (px, _), m in zip(pts, series):
        month_ticks.append(
            f'<text x="{px:.1f}" y="157" text-anchor="middle" class="mono" font-size="9.2" fill="{t["ink_dim"]}">{escape(m["month"][5:])}</text>'
        )
    ticks_svg = "\n    ".join(month_ticks)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="880" height="170" viewBox="0 0 880 170" fill="none">
  <defs>
    <clipPath id="bar-clip-{mode}">
      <rect x="12" y="106" width="396" height="8" rx="4"/>
    </clipPath>
    <linearGradient id="spark-fill-{mode}" x1="0" y1="96" x2="0" y2="144" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{t['sakura']}" stop-opacity="0.22"/>
      <stop offset="100%" stop-color="{t['sakura']}" stop-opacity="0"/>
    </linearGradient>
    <path id="spark-path-{mode}" d="{curve_d}"/>
  </defs>
  <style><![CDATA[
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes pulseDot {{
      0%, 100% {{ r: 3.2px; opacity: 0.9; }}
      50% {{ r: 5.5px; opacity: 0.25; }}
    }}
    .pulse-ring {{ animation: pulseDot 2.4s ease-in-out infinite; }}
  ]]></style>

  <!-- Seamless Page Background -->
  <rect x="0" y="0" width="880" height="170" fill="{t['page']}"/>
  <line x1="8" y1="2" x2="872" y2="2" stroke="{t['rule_soft']}" stroke-width="1"/>

  <!-- Top Quiet Typographic Metrics -->
  {stats_svg}

  <line x1="12" y1="74" x2="868" y2="74" stroke="{t['rule_soft']}" stroke-width="1"/>

  <!-- Bottom-Left: Native-style Segmented Language Bar -->
  <text x="12" y="95" class="sans" font-size="11.5" font-weight="600" fill="{t['ink_muted']}">常用语言分布</text>
  <g clip-path="url(#bar-clip-{mode})">
    <rect x="12" y="106" width="396" height="8" fill="{t['rule_soft']}"/>
    {segs_svg}
  </g>
  <g>{legs_svg}</g>

  <!-- Bottom-Right: Quiet 12-Month Commit Sparkline -->
  <text x="456" y="95" class="sans" font-size="11.5" font-weight="600" fill="{t['ink_muted']}">近 12 个月提交走势</text>
  <text x="864" y="95" text-anchor="end" class="mono" font-size="10.2" fill="{t['ink_dim']}">{escape(peak_text)} · 更新于 {escape(updated_date)}</text>

  <line x1="456" y1="142" x2="864" y2="142" stroke="{t['rule_soft']}" stroke-width="1"/>
  <path d="{area_d}" fill="url(#spark-fill-{mode})"/>
  <path d="{curve_d}" stroke="{t['sakura']}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" fill="none"/>

  <!-- Subtle Breathing Point at Latest Month + Slow Quiet Glider -->
  <circle cx="{last_x:.1f}" cy="{last_y:.1f}" r="4.5" fill="{t['sakura']}" opacity="0.28" class="pulse-ring"/>
  <circle cx="{last_x:.1f}" cy="{last_y:.1f}" r="2.8" fill="{t['sakura']}"/>
  <circle r="2.3" fill="{t['amber']}" opacity="0.85">
    <animateMotion dur="9s" repeatCount="indefinite">
      <mpath href="#spark-path-{mode}"/>
    </animateMotion>
  </circle>

  <g>{ticks_svg}</g>
  <line x1="8" y1="168" x2="872" y2="168" stroke="{t['rule_soft']}" stroke-width="1"/>
</svg>
'''


def build_footer_svg(mode: str) -> str:
    """Whisper-quiet seamless ink-wave & drifting petals footer."""
    t = theme(mode)
    wave = "M0,26 Q110,14 220,26 T440,26 T660,26 T880,26 T1100,26 T1320,26"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="880" height="72" viewBox="0 0 880 72" fill="none">
  <defs>
    <clipPath id="ft-clip-{mode}"><rect x="8" y="0" width="864" height="72"/></clipPath>
    <linearGradient id="ft-fade-{mode}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{t['sakura']}" stop-opacity="0"/>
      <stop offset="20%" stop-color="{t['sakura']}" stop-opacity="0.45"/>
      <stop offset="50%" stop-color="{t['sakura']}" stop-opacity="0.65"/>
      <stop offset="80%" stop-color="{t['sakura']}" stop-opacity="0.45"/>
      <stop offset="100%" stop-color="{t['sakura']}" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <style><![CDATA[
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes driftWave {{ 0%{{transform:translateX(0px);}} 100%{{transform:translateX(-440px);}} }}
    @keyframes floatPetal {{
      0% {{ transform: translate(0px, 0px) rotate(0deg); opacity: 0; }}
      20% {{ opacity: 0.7; }}
      80% {{ opacity: 0.55; }}
      100% {{ transform: translate(-48px, 34px) rotate(140deg); opacity: 0; }}
    }}
    .wave {{ animation: driftWave 16s linear infinite; }}
    .p1 {{ animation: floatPetal 9s linear -2s infinite; }}
    .p2 {{ animation: floatPetal 11s linear -6s infinite; }}
  ]]></style>
  <rect x="0" y="0" width="880" height="72" fill="{t['page']}"/>
  <g clip-path="url(#ft-clip-{mode})">
    <path class="wave" d="{wave}" stroke="url(#ft-fade-{mode})" stroke-width="1.2" fill="none"/>
    <g transform="translate(310, 10)"><path class="p1" d="M0,-4 C2.4,-3.6 3.6,-1 2.4,2 C1.5,3.6 0.6,4 0,2.7 C-0.6,4 -1.5,3.6 -2.4,2 C-3.6,-1 -2.4,-3.6 0,-4 Z" fill="{t['sakura']}"/></g>
    <g transform="translate(610, 12)"><path class="p2" d="M0,-4 C2.4,-3.6 3.6,-1 2.4,2 C1.5,3.6 0.6,4 0,2.7 C-0.6,4 -1.5,3.6 -2.4,2 C-3.6,-1 -2.4,-3.6 0,-4 Z" fill="{t['sakura_soft']}"/></g>
  </g>
  <text x="440" y="52" text-anchor="middle" class="sans" font-size="12.5" fill="{t['ink_muted']}">谢谢来看我的主页，有好玩的项目欢迎随时交流。</text>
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
        f'- `{p["date"]}` — [{p["title"]}]({p["link"]})'
        for p in posts[:4]
    ]
    replacement = f"{start_tag}\n" + "\n".join(lines) + f"\n{end_tag}"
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
        "stats-dark.svg": build_stats_svg("dark", data),
        "stats-light.svg": build_stats_svg("light", data),
        "footer-dark.svg": build_footer_svg("dark"),
        "footer-light.svg": build_footer_svg("light"),
    }
    for filename, svg_content in outputs.items():
        (ASSETS_DIR / filename).write_text(svg_content, encoding="utf-8")

    sync_readme_blog_posts(posts)
    print(f"[ok] Generated {len(outputs)} clean handcrafted SVGs in {ASSETS_DIR}")
    print(
        f"[ok] Stats: repos={data.get('public_repos')}, stars={data.get('stars')}, "
        f"contribs_year={data.get('contributions_year')}, csdn_views={csdn.get('views')}, "
        f"blog_posts={len(posts)}"
    )


if __name__ == "__main__":
    main()
