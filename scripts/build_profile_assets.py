#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate v2 cinematic Sakura Horizon animated SVGs, Bento cards, and sync README blog feed."""
from __future__ import annotations

import base64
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
AVATAR_PATH = ASSETS_DIR / "avatar.jpg"
README_PATH = ROOT / "README.md"

USERNAME = "sakurajh"
AVATAR_URL = "https://avatars.githubusercontent.com/u/121379494?v=4&s=240"
BLOG_RSS_URL = "https://www.sakura.work.gd/rss.xml"
BLOG_BASE_POST_COUNT = 109

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

LANG_COLORS: Dict[str, str] = {
    "Python": "#38bdf8",
    "TypeScript": "#818cf8",
    "JavaScript": "#fbbf24",
    "HTML": "#ff7eb6",
    "CSS": "#c084fc",
    "C": "#34d399",
    "C++": "#2dd4bf",
    "C#": "#a78bfa",
    "Java": "#fb923c",
    "Rust": "#f97316",
    "SQL": "#60a5fa",
}

FONT_SANS = (
    "'Inter', 'PingFang SC', 'Microsoft YaHei', 'Segoe UI', "
    "-apple-system, BlinkMacSystemFont, sans-serif"
)
FONT_MONO = (
    "'JetBrains Mono', 'Fira Code', 'Cascadia Code', ui-monospace, "
    "SFMono-Regular, Consolas, monospace"
)


def http_get_bytes(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 20) -> bytes:
    req_headers = {"User-Agent": UA}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def http_get_text(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 20) -> str:
    return http_get_bytes(url, headers=headers, timeout=timeout).decode("utf-8", "replace")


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


def load_avatar_data_uri() -> str:
    raw: Optional[bytes] = None
    if AVATAR_PATH.exists() and AVATAR_PATH.stat().st_size > 1000:
        raw = AVATAR_PATH.read_bytes()
    else:
        try:
            raw = http_get_bytes(AVATAR_URL, timeout=15)
            AVATAR_PATH.write_bytes(raw)
        except Exception as exc:
            print(f"[warn] Avatar download failed: {exc}", file=sys.stderr)
    if raw:
        return "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
    return ""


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
            {
                "name": name,
                "pct": round(score * 100.0 / total_score, 1),
                "color": LANG_COLORS.get(name, "#a78bfa"),
            }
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


def palette(mode: str) -> Dict[str, str]:
    if mode == "dark":
        return {
            "sky0": "#070914",
            "sky1": "#101028",
            "sky2": "#1c1232",
            "bg0": "#0a0d18",
            "bg1": "#111629",
            "card": "#0e1323",
            "card_inner": "#131a2f",
            "pill": "#151d36",
            "border": "#273252",
            "border_soft": "#1c2540",
            "ink": "#f8fafc",
            "ink_sub": "#cbd5e1",
            "ink_muted": "#94a3b8",
            "ink_dim": "#64748b",
            "sakura": "#ff7eb6",
            "sakura_hi": "#ffb8d8",
            "sakura_deep": "#be185d",
            "violet": "#a78bfa",
            "indigo": "#6366f1",
            "cyan": "#38bdf8",
            "emerald": "#34d399",
            "coral": "#fb923c",
            "gold": "#fbbf24",
            "branch": "#241938",
            "branch_hi": "#432858",
            "hill1": "#12132a",
            "hill2": "#0c0e1e",
            "grid": "#ff7eb6",
            "track": "#1d2640",
            "sheen": "#ffffff",
            "blossom_fill": "#ff9ec7",
            "blossom_center": "#fef08a",
        }
    return {
        "sky0": "#fff9fc",
        "sky1": "#f6f0ff",
        "sky2": "#edf7ff",
        "bg0": "#fdfbff",
        "bg1": "#f5f4ff",
        "card": "#ffffff",
        "card_inner": "#f8f9fe",
        "pill": "#ffffff",
        "border": "#e2e6f3",
        "border_soft": "#edf0f7",
        "ink": "#0f172a",
        "ink_sub": "#334155",
        "ink_muted": "#475569",
        "ink_dim": "#64748b",
        "sakura": "#ec4899",
        "sakura_hi": "#f472b6",
        "sakura_deep": "#9d174d",
        "violet": "#7c3aed",
        "indigo": "#4f46e5",
        "cyan": "#0284c7",
        "emerald": "#059669",
        "coral": "#ea580c",
        "gold": "#d97706",
        "branch": "#8b5e7c",
        "branch_hi": "#b47ea1",
        "hill1": "#efe6fb",
        "hill2": "#e5e9fb",
        "grid": "#a855f7",
        "track": "#e2e8f0",
        "sheen": "#ffffff",
        "blossom_fill": "#f472b6",
        "blossom_center": "#fde047",
    }


def blossom_cluster(cx: float, cy: float, r: float, fill: str, center: str, rot: float = 0.0) -> str:
    """Draw a sculpted 5-petal sakura blossom."""
    petals = []
    for k in range(5):
        ang = rot + k * 72
        petals.append(
            f'<path d="M0,0 C{-r*0.42:.1f},{-r*0.35:.1f} {-r*0.52:.1f},{-r*0.95:.1f} '
            f'{-r*0.14:.1f},{-r*1.05:.1f} L0,{-r*0.86:.1f} L{r*0.14:.1f},{-r*1.05:.1f} '
            f'C{r*0.52:.1f},{-r*0.95:.1f} {r*0.42:.1f},{-r*0.35:.1f} 0,0 Z" '
            f'fill="{fill}" transform="rotate({ang:.1f})"/>'
        )
    return (
        f'<g transform="translate({cx:.1f},{cy:.1f})">'
        + "".join(petals)
        + f'<circle cx="0" cy="0" r="{r*0.20:.1f}" fill="{center}"/>'
        + "</g>"
    )


def build_hero_svg(mode: str, data: Dict[str, Any], avatar_uri: str) -> str:
    p = palette(mode)

    # 22 twinkling stars across the upper sky
    stars_coords = [
        (48, 38, 1.5, 0.0), (112, 24, 1.2, 1.1), (218, 44, 1.8, 2.3),
        (292, 26, 1.1, 0.7), (376, 48, 1.5, 1.9), (448, 22, 1.3, 3.1),
        (526, 40, 1.7, 0.4), (598, 28, 1.2, 2.6), (674, 52, 1.4, 1.5),
        (742, 34, 1.1, 2.9), (824, 56, 1.6, 0.9), (74, 92, 1.2, 2.0),
        (246, 86, 1.0, 1.3), (496, 74, 1.3, 2.8), (642, 92, 1.2, 0.5),
        (852, 128, 1.5, 1.7), (52, 168, 1.1, 3.2), (866, 198, 1.3, 0.8),
        (340, 262, 1.1, 2.1), (560, 250, 1.4, 1.4), (710, 220, 1.2, 2.5),
        (812, 242, 1.5, 0.3),
    ]
    star_nodes = []
    for sx, sy, sr, delay in stars_coords:
        col = p["sakura_hi"] if (sx % 3 == 0) else (p["cyan"] if (sx % 2 == 0) else p["ink"])
        star_nodes.append(
            f'<circle cx="{sx}" cy="{sy}" r="{sr}" fill="{col}" class="star" '
            f'style="animation-delay:{delay:.1f}s;"/>'
        )
    stars_svg = "\n      ".join(star_nodes)

    # Perspective receding cyber-grid rays along horizon y=306..364
    ray_lines = []
    vp_x, vp_y = 450, 272
    for i in range(-9, 10):
        bx = 450 + i * 74
        ray_lines.append(
            f'<line x1="{vp_x}" y1="{vp_y}" x2="{bx}" y2="366" stroke="{p["grid"]}" '
            f'stroke-width="0.9" opacity="0.22"/>'
        )
    rays_svg = "\n        ".join(ray_lines)

    # 18 depth-layered falling sakura petals
    petals = [
        (88, 10.5, -1.2, 1.15, p["sakura"], 0.90),
        (182, 14.2, -6.5, 0.65, p["sakura_hi"], 0.55),
        (265, 9.8, -3.4, 1.05, p["sakura"], 0.85),
        (342, 15.8, -11.2, 0.58, p["violet"], 0.50),
        (418, 11.4, -7.8, 0.88, p["sakura_hi"], 0.78),
        (495, 13.6, -2.1, 0.72, p["sakura"], 0.68),
        (562, 10.2, -5.0, 1.12, p["sakura_hi"], 0.88),
        (632, 14.8, -9.6, 0.62, p["sakura"], 0.58),
        (698, 11.0, -0.8, 0.95, p["sakura_hi"], 0.84),
        (758, 12.8, -4.3, 0.82, p["sakura"], 0.75),
        (818, 9.6, -6.9, 1.08, p["sakura_hi"], 0.90),
        (872, 13.2, -10.5, 0.74, p["sakura"], 0.72),
        (134, 16.4, -12.8, 0.52, p["sakura_hi"], 0.45),
        (308, 13.9, -8.4, 0.68, p["sakura"], 0.62),
        (464, 15.1, -13.1, 0.56, p["sakura_hi"], 0.48),
        (604, 11.8, -3.9, 0.86, p["sakura"], 0.76),
        (734, 15.4, -11.9, 0.60, p["violet"], 0.52),
        (846, 10.8, -2.7, 0.92, p["sakura"], 0.82),
    ]
    petal_nodes = []
    for i, (px, dur, delay, sc, col, op) in enumerate(petals):
        cls = "petal-a" if i % 2 == 0 else "petal-b"
        petal_nodes.append(
            f'<g transform="translate({px}, -18)">'
            f'<g class="{cls}" style="animation-duration:{dur:.1f}s;animation-delay:{delay:.1f}s;">'
            f'<use href="#petal-{mode}" fill="{col}" opacity="{op:.2f}" transform="scale({sc:.2f})"/>'
            f"</g></g>"
        )
    petals_svg = "\n      ".join(petal_nodes)

    # Graceful cherry blossom branch curving in from top-right corner
    blossoms_svg = "\n        ".join(
        [
            blossom_cluster(842, 34, 14.5, p["blossom_fill"], p["blossom_center"], 12),
            blossom_cluster(792, 56, 12.0, p["sakura_hi"], p["blossom_center"], 38),
            blossom_cluster(740, 48, 10.5, p["blossom_fill"], p["blossom_center"], -15),
            blossom_cluster(706, 86, 13.0, p["sakura_hi"], p["blossom_center"], 22),
            blossom_cluster(658, 76, 9.5, p["blossom_fill"], p["blossom_center"], 50),
            blossom_cluster(622, 104, 11.0, p["sakura_hi"], p["blossom_center"], -28),
            blossom_cluster(774, 96, 9.0, p["blossom_fill"], p["blossom_center"], 8),
            blossom_cluster(866, 78, 10.2, p["sakura_hi"], p["blossom_center"], -10),
        ]
    )

    # Real circular avatar or fallback monogram
    if avatar_uri:
        avatar_elem = (
            f'<image href="{avatar_uri}" xlink:href="{avatar_uri}" '
            f'x="104" y="106" width="112" height="112" preserveAspectRatio="xMidYMid slice" '
            f'clip-path="url(#avatar-clip-{mode})"/>'
        )
    else:
        avatar_elem = (
            f'<circle cx="160" cy="162" r="56" fill="{p["card_inner"]}"/>'
            f'<text x="160" y="176" text-anchor="middle" class="sans" font-size="36" '
            f'font-weight="800" fill="{p["sakura"]}">S</text>'
        )

    # Mini soundwave bars at right end of ticker capsule
    mini_eq = []
    for idx, h in enumerate([6, 12, 8, 14, 10, 7]):
        bx = 738 + idx * 6
        dur = 1.1 + idx * 0.18
        mini_eq.append(
            f'<rect x="{bx}" y="{242 - h}" width="3.2" height="{h}" rx="1.6" fill="url(#title-grad-{mode})" '
            f'class="eq-bar" style="transform-origin:{bx + 1.6}px 242px;animation-duration:{dur:.2f}s;"/>'
        )
    mini_eq_svg = "\n      ".join(mini_eq)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="900" height="364" viewBox="0 0 900 364" fill="none">
  <defs>
    <clipPath id="hero-clip-{mode}">
      <rect x="1" y="1" width="898" height="362" rx="22"/>
    </clipPath>
    <clipPath id="avatar-clip-{mode}">
      <circle cx="160" cy="162" r="56"/>
    </clipPath>
    <clipPath id="grid-clip-{mode}">
      <rect x="1" y="302" width="898" height="61"/>
    </clipPath>
    <linearGradient id="sky-grad-{mode}" x1="0" y1="0" x2="900" y2="364" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['sky0']}"/>
      <stop offset="55%" stop-color="{p['sky1']}"/>
      <stop offset="100%" stop-color="{p['sky2']}"/>
    </linearGradient>
    <linearGradient id="aurora-a-{mode}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{p['cyan']}" stop-opacity="0"/>
      <stop offset="28%" stop-color="{p['violet']}" stop-opacity="0.34"/>
      <stop offset="58%" stop-color="{p['sakura']}" stop-opacity="0.42"/>
      <stop offset="82%" stop-color="{p['cyan']}" stop-opacity="0.28"/>
      <stop offset="100%" stop-color="{p['sakura']}" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="aurora-b-{mode}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{p['sakura']}" stop-opacity="0"/>
      <stop offset="35%" stop-color="{p['cyan']}" stop-opacity="0.26"/>
      <stop offset="68%" stop-color="{p['indigo']}" stop-opacity="0.34"/>
      <stop offset="100%" stop-color="{p['sakura']}" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="title-grad-{mode}" x1="256" y1="90" x2="580" y2="165" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['sakura']}">
        <animate attributeName="stop-color" values="{p['sakura']};{p['violet']};{p['cyan']};{p['sakura']}" dur="7s" repeatCount="indefinite"/>
      </stop>
      <stop offset="50%" stop-color="{p['violet']}">
        <animate attributeName="stop-color" values="{p['violet']};{p['cyan']};{p['sakura']};{p['violet']}" dur="7s" repeatCount="indefinite"/>
      </stop>
      <stop offset="100%" stop-color="{p['cyan']}">
        <animate attributeName="stop-color" values="{p['cyan']};{p['sakura']};{p['violet']};{p['cyan']}" dur="7s" repeatCount="indefinite"/>
      </stop>
    </linearGradient>
    <linearGradient id="ring-grad-{mode}" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="{p['sakura']}"/>
      <stop offset="50%" stop-color="{p['violet']}"/>
      <stop offset="100%" stop-color="{p['cyan']}"/>
    </linearGradient>
    <linearGradient id="horizon-glow-{mode}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{p['sakura']}" stop-opacity="0"/>
      <stop offset="30%" stop-color="{p['sakura']}" stop-opacity="0.65"/>
      <stop offset="50%" stop-color="{p['cyan']}" stop-opacity="0.85"/>
      <stop offset="70%" stop-color="{p['violet']}" stop-opacity="0.65"/>
      <stop offset="100%" stop-color="{p['cyan']}" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="border-beam-{mode}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{p['sakura']}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{p['sakura']}" stop-opacity="0.95"/>
      <stop offset="100%" stop-color="{p['cyan']}" stop-opacity="0"/>
    </linearGradient>
    <radialGradient id="avatar-aura-{mode}" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{p['sakura']}" stop-opacity="0.48"/>
      <stop offset="55%" stop-color="{p['indigo']}" stop-opacity="0.22"/>
      <stop offset="100%" stop-color="{p['cyan']}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="moon-glow-{mode}" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{p['sakura_hi']}" stop-opacity="0.30"/>
      <stop offset="100%" stop-color="{p['sakura']}" stop-opacity="0"/>
    </radialGradient>
    <filter id="aurora-blur-{mode}" x="-15%" y="-30%" width="130%" height="160%">
      <feGaussianBlur stdDeviation="16"/>
    </filter>
    <path id="petal-{mode}" d="M0,-7.5 C4.4,-7 7,-1.8 4.8,3.8 C3.2,7 1.2,7.8 0,5.2 C-1.2,7.8 -3.2,7 -4.8,3.8 C-7,-1.8 -4.4,-7 0,-7.5 Z"/>
  </defs>

  <style><![CDATA[
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes auroraShiftA {{
      0%, 100% {{ transform: translate(0px, 0px) scaleY(1); }}
      50% {{ transform: translate(36px, -12px) scaleY(1.14); }}
    }}
    @keyframes auroraShiftB {{
      0%, 100% {{ transform: translate(0px, 0px) scaleY(1); }}
      50% {{ transform: translate(-42px, 14px) scaleY(0.9); }}
    }}
    @keyframes branchSway {{
      0%, 100% {{ transform: rotate(0deg); }}
      50% {{ transform: rotate(1.6deg); }}
    }}
    @keyframes petalA {{
      0% {{ transform: translate(0px, 0px) rotate(0deg) scaleX(1); opacity: 0; }}
      10% {{ opacity: 1; }}
      35% {{ transform: translate(-44px, 128px) rotate(120deg) scaleX(0.65); }}
      70% {{ transform: translate(-88px, 265px) rotate(245deg) scaleX(1.0); }}
      90% {{ opacity: 0.85; }}
      100% {{ transform: translate(-126px, 398px) rotate(360deg) scaleX(0.75); opacity: 0; }}
    }}
    @keyframes petalB {{
      0% {{ transform: translate(0px, 0px) rotate(25deg) scaleX(0.9); opacity: 0; }}
      12% {{ opacity: 1; }}
      45% {{ transform: translate(-62px, 175px) rotate(-135deg) scaleX(0.55); }}
      88% {{ opacity: 0.85; }}
      100% {{ transform: translate(-140px, 398px) rotate(-320deg) scaleX(1); opacity: 0; }}
    }}
    @keyframes spinCW {{
      0% {{ transform: rotate(0deg); }}
      100% {{ transform: rotate(360deg); }}
    }}
    @keyframes spinCCW {{
      0% {{ transform: rotate(360deg); }}
      100% {{ transform: rotate(0deg); }}
    }}
    @keyframes starTwinkle {{
      0%, 100% {{ opacity: 0.20; }}
      50% {{ opacity: 0.95; }}
    }}
    @keyframes pingRing {{
      0% {{ transform: scale(0.8); opacity: 0.9; }}
      85%, 100% {{ transform: scale(2.6); opacity: 0; }}
    }}
    @keyframes lineCycle1 {{
      0%, 28% {{ opacity: 1; transform: translateY(0px); }}
      33%, 95% {{ opacity: 0; transform: translateY(-6px); }}
      96% {{ opacity: 0; transform: translateY(6px); }}
      100% {{ opacity: 1; transform: translateY(0px); }}
    }}
    @keyframes lineCycle2 {{
      0%, 30% {{ opacity: 0; transform: translateY(6px); }}
      35%, 62% {{ opacity: 1; transform: translateY(0px); }}
      67%, 100% {{ opacity: 0; transform: translateY(-6px); }}
    }}
    @keyframes lineCycle3 {{
      0%, 64% {{ opacity: 0; transform: translateY(6px); }}
      69%, 94% {{ opacity: 1; transform: translateY(0px); }}
      99%, 100% {{ opacity: 0; transform: translateY(-6px); }}
    }}
    @keyframes eqPulse {{
      0%, 100% {{ transform: scaleY(0.32); }}
      50% {{ transform: scaleY(1); }}
    }}
    @keyframes gridMove {{
      0% {{ transform: translateY(0px); opacity: 0.15; }}
      30% {{ opacity: 0.36; }}
      100% {{ transform: translateY(58px); opacity: 0.08; }}
    }}
    @keyframes borderSweep {{
      0% {{ stroke-dashoffset: 2520; }}
      100% {{ stroke-dashoffset: 0; }}
    }}
    .aurora-a {{ animation: auroraShiftA 13s ease-in-out infinite; }}
    .aurora-b {{ animation: auroraShiftB 17s ease-in-out infinite; }}
    .branch-sway {{ transform-origin: 900px 10px; animation: branchSway 7s ease-in-out infinite; }}
    .petal-a {{ animation: petalA 12s linear infinite; }}
    .petal-b {{ animation: petalB 14s linear infinite; }}
    .ring-cw {{ transform-origin: 160px 162px; animation: spinCW 24s linear infinite; }}
    .ring-ccw {{ transform-origin: 160px 162px; animation: spinCCW 15s linear infinite; }}
    .star {{ animation: starTwinkle 3.4s ease-in-out infinite; }}
    .ping-ring {{ transform-origin: 201px 203px; animation: pingRing 2.2s ease-out infinite; }}
    .line-1 {{ animation: lineCycle1 12s ease-in-out infinite; }}
    .line-2 {{ animation: lineCycle2 12s ease-in-out infinite; }}
    .line-3 {{ animation: lineCycle3 12s ease-in-out infinite; }}
    .eq-bar {{ animation: eqPulse 1.5s ease-in-out infinite; }}
    .grid-h1 {{ animation: gridMove 3.2s linear infinite; }}
    .grid-h2 {{ animation: gridMove 3.2s linear -1.06s infinite; }}
    .grid-h3 {{ animation: gridMove 3.2s linear -2.13s infinite; }}
    .border-trace {{ stroke-dasharray: 280 2240; animation: borderSweep 8.5s linear infinite; }}
  ]]></style>

  <g clip-path="url(#hero-clip-{mode})">
    <!-- Twilight Sky -->
    <rect x="0" y="0" width="900" height="364" fill="url(#sky-grad-{mode})"/>

    <!-- Flowing Organic Aurora Silk Ribbons -->
    <g filter="url(#aurora-blur-{mode})">
      <path class="aurora-a" d="M-60,118 C130,36 280,192 490,94 C660,14 780,136 960,64 L960,148 C770,210 640,94 480,174 C290,264 130,118 -60,186 Z" fill="url(#aurora-a-{mode})"/>
      <path class="aurora-b" d="M-40,212 C190,142 360,268 580,176 C730,114 830,198 960,154 L960,226 C810,264 700,188 560,248 C350,334 170,212 -40,270 Z" fill="url(#aurora-b-{mode})"/>
    </g>

    <!-- Soft Luminous Moon Halo Behind Cherry Branch -->
    <circle cx="776" cy="116" r="118" fill="url(#moon-glow-{mode})"/>
    <circle cx="776" cy="116" r="34" fill="{p['sakura_hi']}" opacity="0.16"/>
    <circle cx="776" cy="116" r="24" fill="{p['sakura_hi']}" opacity="0.22"/>

    <!-- Twinkling Starfield -->
    <g>
      {stars_svg}
    </g>

    <!-- Distant Layered Twilight Hills Silhouette -->
    <path d="M0,302 Q140,264 290,288 T610,276 T900,294 L900,364 L0,364 Z" fill="{p['hill1']}" opacity="0.92"/>
    <path d="M0,312 Q210,288 430,304 T900,300 L900,364 L0,364 Z" fill="{p['hill2']}"/>

    <!-- Receding Animated Perspective Cyber-Horizon Grid -->
    <g clip-path="url(#grid-clip-{mode})">
      {rays_svg}
      <line class="grid-h1" x1="0" y1="305" x2="900" y2="305" stroke="{p['grid']}" stroke-width="1"/>
      <line class="grid-h2" x1="0" y1="305" x2="900" y2="305" stroke="{p['grid']}" stroke-width="1"/>
      <line class="grid-h3" x1="0" y1="305" x2="900" y2="305" stroke="{p['grid']}" stroke-width="1"/>
    </g>
    <line x1="20" y1="302" x2="880" y2="302" stroke="url(#horizon-glow-{mode})" stroke-width="1.4"/>

    <!-- Graceful Swaying Sakura Branch Silhouette (Top-Right) -->
    <g class="branch-sway">
      <path d="M906,12 C844,28 776,56 710,82 C666,99 634,106 602,110" stroke="{p['branch']}" stroke-width="4.2" stroke-linecap="round"/>
      <path d="M812,42 C780,38 756,42 732,50" stroke="{p['branch']}" stroke-width="2.6" stroke-linecap="round"/>
      <path d="M746,68 C754,84 764,92 782,100" stroke="{p['branch']}" stroke-width="2.2" stroke-linecap="round"/>
      <path d="M684,92 C668,84 658,76 648,68" stroke="{p['branch_hi']}" stroke-width="2" stroke-linecap="round"/>
      <path d="M852,28 C858,52 864,66 872,84" stroke="{p['branch']}" stroke-width="2.2" stroke-linecap="round"/>
      {blossoms_svg}
    </g>

    <!-- 18 Depth-Layered Falling Sakura Petals -->
    <g>
      {petals_svg}
    </g>

    <!-- LEFT CENTERPIECE: Real Avatar + Counter-Rotating Holographic Orbital Rings -->
    <circle cx="160" cy="162" r="98" fill="url(#avatar-aura-{mode})"/>
    <!-- Outer Rotating HUD Dashed Ring -->
    <g class="ring-cw">
      <circle cx="160" cy="162" r="76" stroke="{p['border']}" stroke-width="1.3" stroke-dasharray="10 7 3 7"/>
      <path d="M160,86 A76,76 0 0 1 226,124" stroke="{p['cyan']}" stroke-width="2.2" stroke-linecap="round"/>
      <path d="M160,238 A76,76 0 0 1 94,200" stroke="{p['sakura']}" stroke-width="2.2" stroke-linecap="round"/>
      <circle cx="226" cy="124" r="3" fill="{p['cyan']}"/>
    </g>
    <!-- Inner Counter-Rotating Gradient Halo -->
    <g class="ring-ccw">
      <circle cx="160" cy="162" r="65" stroke="url(#ring-grad-{mode})" stroke-width="2" stroke-dasharray="145 75 95 95" stroke-linecap="round"/>
      <circle cx="160" cy="97" r="3.4" fill="{p['sakura']}"/>
      <circle cx="160" cy="227" r="2.6" fill="{p['violet']}"/>
    </g>
    <!-- Circular Avatar Image -->
    {avatar_elem}
    <circle cx="160" cy="162" r="56.5" stroke="url(#ring-grad-{mode})" stroke-width="2"/>
    <!-- Live Breathing Status Beacon -->
    <circle class="ping-ring" cx="201" cy="203" r="6" fill="{p['emerald']}"/>
    <circle cx="201" cy="203" r="6" fill="{p['emerald']}" stroke="{p['sky0']}" stroke-width="2.2"/>

    <!-- RIGHT COMPOSITION: Kinetic Editorial Identity -->
    <!-- Eyebrow HUD Tag -->
    <rect x="268" y="66" width="298" height="26" rx="13" fill="{p['card']}" fill-opacity="0.78" stroke="{p['border']}" stroke-width="1"/>
    <circle cx="283" cy="79" r="3.4" fill="{p['sakura']}"/>
    <text x="295" y="83" class="mono" font-size="10.5" font-weight="700" letter-spacing="1.0" fill="{p['ink_muted']}">SAKURA LAB // XI'AN · UTC+8</text>

    <!-- Huge Shimmering Wordmark + Seal Badge -->
    <text x="266" y="154" class="sans" font-size="62" font-weight="900" letter-spacing="-2" fill="url(#title-grad-{mode})">sakurajh</text>
    <rect x="532" y="114" width="64" height="28" rx="14" fill="{p['sakura']}" fill-opacity="0.16" stroke="{p['sakura']}" stroke-opacity="0.65" stroke-width="1.2"/>
    <text x="564" y="132.5" text-anchor="middle" class="sans" font-size="13.5" font-weight="800" fill="{p['sakura']}">小赵</text>

    <!-- Focus Domain Subtitle -->
    <text x="268" y="191" class="sans" font-size="15.2" font-weight="600" fill="{p['ink_sub']}">科学计算工具 · 3D 机械臂数字孪生 · AI 全栈 · 嵌入式硬件</text>

    <!-- Animated Kinetic Glass Ticker Capsule -->
    <rect x="268" y="213" width="522" height="44" rx="22" fill="{p['card']}" fill-opacity="0.82" stroke="{p['border']}" stroke-width="1.1"/>
    <text x="288" y="239.5" class="mono" font-size="14" font-weight="800" fill="{p['sakura']}">❯</text>
    <g class="line-1">
      <text x="308" y="239.5" class="sans" font-size="13.2" font-weight="500" fill="{p['ink']}">把重复劳动变成一键脚本 · Automate Everything</text>
    </g>
    <g class="line-2">
      <text x="308" y="239.5" class="sans" font-size="13.2" font-weight="500" fill="{p['ink']}">从 STM32 电路板到 Three.js 六轴机械臂数字孪生</text>
    </g>
    <g class="line-3">
      <text x="308" y="239.5" class="sans" font-size="13.2" font-weight="500" fill="{p['ink']}">不必仰望别人，自己亦是风景 · Keep Coding &amp; Curious</text>
    </g>
    <!-- Live Equalizer Pulse inside Ticker -->
    <g>
      {mini_eq_svg}
    </g>

    <!-- Bottom Horizon Telemetry Stamp -->
    <text x="38" y="344" class="mono" font-size="10.2" letter-spacing="0.8" fill="{p['ink_dim']}">34.26°N 108.95°E  ·  EXPLORE · BUILD · SHIP</text>
    <text x="862" y="344" text-anchor="end" class="mono" font-size="10.2" letter-spacing="0.8" fill="{p['ink_dim']}">{data.get('public_repos', 24)} REPOS  ·  ★ {data.get('stars', 16)}  ·  CSDN {fmt_compact_num(int(data.get('csdn', {}).get('views', 55660)))}+</text>
  </g>

  <!-- Crisp Static Frame + Animated Travelling Neon Highlight -->
  <rect x="1" y="1" width="898" height="362" rx="22" stroke="{p['border']}" stroke-width="1.2"/>
  <rect class="border-trace" x="1" y="1" width="898" height="362" rx="22" stroke="url(#border-beam-{mode})" stroke-width="1.8"/>
</svg>
'''


def build_dock_button_svg(
    mode: str,
    btn_id: str,
    title: str,
    subtitle: str,
    accent: str,
    icon_svg: str,
    delay: float,
) -> str:
    p = palette(mode)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="216" height="56" viewBox="0 0 216 56" fill="none">
  <defs>
    <clipPath id="btn-clip-{btn_id}-{mode}">
      <rect x="1" y="1" width="214" height="54" rx="14"/>
    </clipPath>
    <linearGradient id="btn-bg-{btn_id}-{mode}" x1="0" y1="0" x2="216" y2="56" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['card']}"/>
      <stop offset="100%" stop-color="{p['card_inner']}"/>
    </linearGradient>
    <linearGradient id="btn-sheen-{btn_id}-{mode}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{p['sheen']}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{p['sheen']}" stop-opacity="0.16"/>
      <stop offset="100%" stop-color="{p['sheen']}" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <style><![CDATA[
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes sheenSlide {{
      0%, 62% {{ transform: translateX(-90px) skewX(-20deg); }}
      100% {{ transform: translateX(300px) skewX(-20deg); }}
    }}
    .sheen {{ animation: sheenSlide 5.6s ease-in-out {delay:.1f}s infinite; }}
  ]]></style>
  <g clip-path="url(#btn-clip-{btn_id}-{mode})">
    <rect x="1" y="1" width="214" height="54" rx="14" fill="url(#btn-bg-{btn_id}-{mode})"/>
    <circle cx="28" cy="28" r="24" fill="{accent}" opacity="0.14"/>
    <rect class="sheen" x="0" y="0" width="64" height="56" fill="url(#btn-sheen-{btn_id}-{mode})"/>
    <!-- Icon Container -->
    <rect x="12" y="12" width="32" height="32" rx="10" fill="{accent}" fill-opacity="0.16" stroke="{accent}" stroke-opacity="0.45" stroke-width="1"/>
    <g transform="translate(18, 18)">{icon_svg}</g>
    <!-- Labels -->
    <text x="54" y="25" class="sans" font-size="12.5" font-weight="700" fill="{p['ink']}">{escape(title)}</text>
    <text x="54" y="42" class="mono" font-size="10.2" fill="{p['ink_muted']}">{escape(subtitle)}</text>
    <!-- Right arrow -->
    <text x="199" y="33" text-anchor="end" class="mono" font-size="12" font-weight="700" fill="{accent}">↗</text>
  </g>
  <rect x="1" y="1" width="214" height="54" rx="14" stroke="{p['border']}" stroke-width="1.1"/>
</svg>
'''


def build_bento_card_svg(
    mode: str,
    card_id: str,
    index_label: str,
    badge_text: str,
    title: str,
    desc_line1: str,
    desc_line2: str,
    tags: List[str],
    accent: str,
    accent2: str,
    artwork_svg: str,
    extra_css: str = "",
) -> str:
    p = palette(mode)
    # Build bottom tags row
    tag_nodes = []
    tx = 22.0
    for tg in tags:
        tw = round(max(46.0, measure_text_px(tg, 10.2) + 18.0), 1)
        tag_nodes.append(
            f'<rect x="{tx:.1f}" y="170" width="{tw:.1f}" height="22" rx="11" '
            f'fill="{p["pill"]}" stroke="{p["border"]}" stroke-width="1"/>'
            f'<text x="{tx + tw / 2:.1f}" y="184.5" text-anchor="middle" class="mono" '
            f'font-size="10.0" font-weight="600" fill="{p["ink_sub"]}">{escape(tg)}</text>'
        )
        tx += tw + 7.0
    tags_svg = "\n    ".join(tag_nodes)

    badge_w = round(max(68.0, measure_text_px(badge_text, 9.8) + 22.0), 1)
    badge_x = 420.0 - badge_w

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="442" height="214" viewBox="0 0 442 214" fill="none">
  <defs>
    <clipPath id="card-clip-{card_id}-{mode}">
      <rect x="1" y="1" width="440" height="212" rx="18"/>
    </clipPath>
    <linearGradient id="cbg-{card_id}-{mode}" x1="0" y1="0" x2="442" y2="214" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['card']}"/>
      <stop offset="100%" stop-color="{p['card_inner']}"/>
    </linearGradient>
    <radialGradient id="cglow-{card_id}-{mode}" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{accent}" stop-opacity="0.28"/>
      <stop offset="100%" stop-color="{accent}" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="ctop-{card_id}-{mode}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{accent}"/>
      <stop offset="100%" stop-color="{accent2}"/>
    </linearGradient>
  </defs>
  <style><![CDATA[
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes dotBeat {{
      0%, 100% {{ opacity: 0.45; }}
      50% {{ opacity: 1; }}
    }}
    .dot-beat {{ animation: dotBeat 2.4s ease-in-out infinite; }}
    {extra_css}
  ]]></style>

  <g clip-path="url(#card-clip-{card_id}-{mode})">
    <rect x="0" y="0" width="442" height="214" fill="url(#cbg-{card_id}-{mode})"/>
    <!-- Ambient corner glow behind live artwork -->
    <circle cx="366" cy="116" r="108" fill="url(#cglow-{card_id}-{mode})"/>
    <!-- Subtle top accent bar -->
    <rect x="22" y="1" width="96" height="2.8" rx="1.4" fill="url(#ctop-{card_id}-{mode})"/>

    <!-- Top Eyebrow & Live Badge -->
    <circle cx="26" cy="29" r="3.2" fill="{accent}" class="dot-beat"/>
    <text x="37" y="33" class="mono" font-size="10.0" font-weight="700" letter-spacing="0.8" fill="{accent}">{escape(index_label)}</text>
    <rect x="{badge_x:.1f}" y="18" width="{badge_w:.1f}" height="21" rx="10.5" fill="{accent}" fill-opacity="0.15" stroke="{accent}" stroke-opacity="0.45" stroke-width="0.9"/>
    <text x="{badge_x + badge_w / 2:.1f}" y="31.8" text-anchor="middle" class="mono" font-size="9.5" font-weight="700" fill="{accent}">{escape(badge_text)}</text>

    <!-- Left Content -->
    <text x="22" y="72" class="sans" font-size="18.2" font-weight="800" fill="{p['ink']}">{escape(title)}</text>
    <text x="22" y="102" class="sans" font-size="12.2" fill="{p['ink_sub']}">{escape(desc_line1)}</text>
    <text x="22" y="123" class="sans" font-size="12.2" fill="{p['ink_muted']}">{escape(desc_line2)}</text>

    <!-- Bottom Tech Pills -->
    {tags_svg}

    <!-- Right-Side Live Animated Vector Artwork -->
    <g transform="translate(294, 48)">
      {artwork_svg}
    </g>
  </g>
  <rect x="1" y="1" width="440" height="212" rx="18" stroke="{p['border']}" stroke-width="1.2"/>
</svg>
'''


def build_feature_cards(mode: str) -> Dict[str, str]:
    p = palette(mode)

    # 1. Animated 6-Axis Articulated Robotic Arm Blueprint
    art_robotics = f'''
      <ellipse cx="64" cy="128" rx="52" ry="13" stroke="{p['sakura']}" stroke-opacity="0.45" stroke-width="1.2" stroke-dasharray="5 4"/>
      <ellipse cx="64" cy="128" rx="34" ry="8" fill="{p['sakura']}" fill-opacity="0.14" stroke="{p['cyan']}" stroke-opacity="0.6" stroke-width="1"/>
      <!-- Base pedestal -->
      <rect x="46" y="114" width="36" height="14" rx="4" fill="{p['pill']}" stroke="{p['sakura']}" stroke-width="1.5"/>
      <!-- Articulated Lower Arm -->
      <g class="arm-base">
        <line x1="64" y1="114" x2="40" y2="68" stroke="{p['sakura']}" stroke-width="6.5" stroke-linecap="round"/>
        <line x1="64" y1="114" x2="40" y2="68" stroke="{p['ink']}" stroke-width="1.6" stroke-linecap="round" opacity="0.6"/>
        <circle cx="64" cy="114" r="7" fill="{p['card']}" stroke="{p['sakura']}" stroke-width="2"/>
        <!-- Upper Forearm + Gripper -->
        <g class="arm-elbow">
          <line x1="40" y1="68" x2="94" y2="38" stroke="{p['cyan']}" stroke-width="5.2" stroke-linecap="round"/>
          <line x1="40" y1="68" x2="94" y2="38" stroke="{p['ink']}" stroke-width="1.2" stroke-linecap="round" opacity="0.65"/>
          <circle cx="40" cy="68" r="6.5" fill="{p['card']}" stroke="{p['cyan']}" stroke-width="2"/>
          <!-- End Effector + Laser Scan -->
          <g class="arm-wrist">
            <line x1="94" y1="38" x2="108" y2="54" stroke="{p['violet']}" stroke-width="3.2" stroke-linecap="round"/>
            <path d="M104,56 L112,50 M108,58 L116,54" stroke="{p['sakura']}" stroke-width="2" stroke-linecap="round"/>
            <circle cx="94" cy="38" r="5" fill="{p['card']}" stroke="{p['violet']}" stroke-width="1.8"/>
            <circle cx="112" cy="56" r="10" fill="{p['cyan']}" opacity="0.22" class="dot-beat"/>
            <circle cx="112" cy="56" r="3" fill="{p['cyan']}"/>
          </g>
        </g>
      </g>
      <text x="64" y="150" text-anchor="middle" class="mono" font-size="8.8" fill="{p['ink_dim']}">6-DOF KINEMATICS</text>
    '''
    css_robotics = """
      @keyframes armBase { 0%,100%{transform:rotate(-8deg);} 50%{transform:rotate(10deg);} }
      @keyframes armElbow { 0%,100%{transform:rotate(12deg);} 50%{transform:rotate(-16deg);} }
      @keyframes armWrist { 0%,100%{transform:rotate(-10deg);} 50%{transform:rotate(14deg);} }
      .arm-base { transform-origin: 64px 114px; animation: armBase 5.2s ease-in-out infinite; }
      .arm-elbow { transform-origin: 40px 68px; animation: armElbow 5.2s ease-in-out infinite; }
      .arm-wrist { transform-origin: 94px 38px; animation: armWrist 3.8s ease-in-out infinite; }
    """

    # 2. Animated Molecular Dynamics Orbital Atom + GPU Cluster Rack
    art_hpc = f'''
      <g transform="translate(66, 62)">
        <ellipse rx="46" ry="17" stroke="{p['cyan']}" stroke-opacity="0.72" stroke-width="1.4" transform="rotate(-24)"/>
        <ellipse rx="46" ry="17" stroke="{p['violet']}" stroke-opacity="0.72" stroke-width="1.4" transform="rotate(34)"/>
        <ellipse rx="46" ry="17" stroke="{p['sakura']}" stroke-opacity="0.65" stroke-width="1.4" transform="rotate(88)"/>
        <circle r="11" fill="{p['cyan']}" opacity="0.22" class="dot-beat"/>
        <circle r="5.5" fill="{p['cyan']}"/>
        <!-- Orbiting Atoms -->
        <g transform="rotate(-24)">
          <circle r="3.6" fill="{p['sakura']}">
            <animateMotion dur="4.2s" repeatCount="indefinite" path="M-46,0 A46,17 0 1,0 46,0 A46,17 0 1,0 -46,0"/>
          </circle>
        </g>
        <g transform="rotate(34)">
          <circle r="3.4" fill="{p['cyan']}">
            <animateMotion dur="5.0s" repeatCount="indefinite" path="M46,0 A46,17 0 1,0 -46,0 A46,17 0 1,0 46,0"/>
          </circle>
        </g>
        <g transform="rotate(88)">
          <circle r="3.2" fill="{p['violet']}">
            <animateMotion dur="3.8s" repeatCount="indefinite" path="M-46,0 A46,17 0 1,0 46,0 A46,17 0 1,0 -46,0"/>
          </circle>
        </g>
      </g>
      <!-- Mini GPU Node Rack -->
      <rect x="20" y="120" width="92" height="18" rx="5" fill="{p['pill']}" stroke="{p['border']}" stroke-width="1"/>
      <circle cx="32" cy="129" r="2.8" fill="{p['emerald']}" class="dot-beat"/>
      <circle cx="43" cy="129" r="2.8" fill="{p['cyan']}" class="dot-beat" style="animation-delay:0.5s;"/>
      <circle cx="54" cy="129" r="2.8" fill="{p['sakura']}" class="dot-beat" style="animation-delay:1.0s;"/>
      <text x="104" y="132" text-anchor="end" class="mono" font-size="8.2" fill="{p['ink_muted']}">GPU×8</text>
      <text x="66" y="150" text-anchor="middle" class="mono" font-size="8.8" fill="{p['ink_dim']}">MD · CLUSTER</text>
    '''

    # 3. Animated Levitating Isometric 3D Procedural Cube / Manor Crystal
    art_3d = f'''
      <ellipse cx="66" cy="132" rx="38" ry="9" fill="{p['violet']}" opacity="0.16" class="shadow-pulse"/>
      <g class="iso-float">
        <!-- Isometric 3D Wireframe + Translucent Facets -->
        <polygon points="66,24 106,46 66,68 26,46" fill="{p['violet']}" fill-opacity="0.24" stroke="{p['violet']}" stroke-width="1.5"/>
        <polygon points="26,46 66,68 66,112 26,90" fill="{p['indigo']}" fill-opacity="0.20" stroke="{p['violet']}" stroke-width="1.4"/>
        <polygon points="106,46 66,68 66,112 106,90" fill="{p['sakura']}" fill-opacity="0.18" stroke="{p['sakura']}" stroke-width="1.4"/>
        <!-- Inner Floating Core Octahedron -->
        <polygon points="66,48 82,68 66,88 50,68" fill="{p['cyan']}" fill-opacity="0.32" stroke="{p['cyan']}" stroke-width="1.2"/>
        <circle cx="66" cy="68" r="4" fill="{p['sakura']}" class="dot-beat"/>
        <!-- Tiny Orbiting Sparkles -->
        <circle cx="20" cy="36" r="2.5" fill="{p['sakura']}" class="dot-beat"/>
        <circle cx="112" cy="34" r="2.2" fill="{p['cyan']}" class="dot-beat" style="animation-delay:0.8s;"/>
        <circle cx="108" cy="102" r="2.4" fill="{p['gold']}" class="dot-beat" style="animation-delay:1.4s;"/>
      </g>
      <text x="66" y="150" text-anchor="middle" class="mono" font-size="8.8" fill="{p['ink_dim']}">PROCEDURAL 3D</text>
    '''
    css_3d = """
      @keyframes isoFloat { 0%,100%{transform:translateY(0px);} 50%{transform:translateY(-7px);} }
      @keyframes shadowPulse { 0%,100%{transform:scale(1);opacity:0.22;} 50%{transform:scale(0.82);opacity:0.10;} }
      .iso-float { animation: isoFloat 4.4s ease-in-out infinite; }
      .shadow-pulse { transform-origin: 66px 132px; animation: shadowPulse 4.4s ease-in-out infinite; }
    """

    # 4. Animated AI Vision HUD Scanner + Retro Film Route
    art_ai = f'''
      <!-- Viewfinder Frame -->
      <rect x="18" y="14" width="96" height="92" rx="12" fill="{p['pill']}" fill-opacity="0.65" stroke="{p['border']}" stroke-width="1"/>
      <!-- Corner Brackets -->
      <path d="M26,34 V24 H36 M96,24 H106 V34 M106,86 V96 H96 M36,96 H26 V86" stroke="{p['emerald']}" stroke-width="2" stroke-linecap="round"/>
      <!-- Stylized Face / Vision Geometry -->
      <circle cx="66" cy="54" r="18" stroke="{p['cyan']}" stroke-width="1.4" stroke-dasharray="4 3"/>
      <circle cx="60" cy="51" r="2.2" fill="{p['emerald']}"/>
      <circle cx="72" cy="51" r="2.2" fill="{p['emerald']}"/>
      <path d="M59,61 Q66,67 73,61" stroke="{p['sakura']}" stroke-width="1.8" stroke-linecap="round"/>
      <!-- Animated Laser Scan Line -->
      <line class="ai-scan" x1="26" y1="26" x2="106" y2="26" stroke="{p['emerald']}" stroke-width="2" opacity="0.85"/>
      <!-- Travel Route Mini Bar -->
      <path d="M24,126 Q48,116 66,126 T108,122" stroke="{p['coral']}" stroke-width="1.8" stroke-dasharray="3 3" fill="none"/>
      <circle cx="24" cy="126" r="3" fill="{p['emerald']}"/>
      <circle cx="66" cy="126" r="3" fill="{p['sakura']}"/>
      <circle cx="108" cy="122" r="3.5" fill="{p['coral']}" class="dot-beat"/>
      <text x="66" y="150" text-anchor="middle" class="mono" font-size="8.8" fill="{p['ink_dim']}">VISION · FILM</text>
    '''
    css_ai = """
      @keyframes aiScan { 0%,100%{transform:translateY(4px);} 50%{transform:translateY(64px);} }
      .ai-scan { animation: aiScan 3.2s ease-in-out infinite; }
    """

    return {
        f"card-robotics-{mode}.svg": build_bento_card_svg(
            mode,
            "robotics",
            "01 · 3D ROBOTICS",
            "LIVE 3D ↗",
            "六轴机械臂 & 数字孪生",
            "单文件离线 Three.js 3D 教学演示台",
            "关节驱动 · 爆炸分层 · 透明外壳与实时剖面",
            ["Three.js", "WebGL", "AERO-6X"],
            p["sakura"],
            p["cyan"],
            art_robotics,
            css_robotics,
        ),
        f"card-hpc-{mode}.svg": build_bento_card_svg(
            mode,
            "hpc",
            "02 · HPC & SIMULATION",
            "PYTHON · WSL2",
            "分子动力学 & 超算助手",
            "CHARMM-GUI → GROMACS 全流程自动化",
            "搭配西电超算 JSUB 图形化一键脚本工具",
            ["Python", "GROMACS", "JSUB"],
            p["cyan"],
            p["violet"],
            art_hpc,
        ),
        f"card-creative3d-{mode}.svg": build_bento_card_svg(
            mode,
            "creative3d",
            "03 · CREATIVE 3D",
            "THREE.JS · PET",
            "程序化古宅 & 3D 桌宠",
            "Hollow Manor 随机种子第一人称 3D 漫游",
            "小申桌宠 · Electron + Three.js 桌面伴侣",
            ["TypeScript", "Electron", "3D"],
            p["violet"],
            p["sakura"],
            art_3d,
            css_3d,
        ),
        f"card-fullstack-{mode}.svg": build_bento_card_svg(
            mode,
            "fullstack",
            "04 · AI & FULL-STACK",
            "DEMO LIVE ↗",
            "情绪识别教学 & 胶片旅记",
            "FastAPI + OpenCV 实时情绪识别与学情画像",
            "复古胶片摄影日志 + Supabase 互动地图",
            ["FastAPI", "OpenCV", "Supabase"],
            p["emerald"],
            p["coral"],
            art_ai,
            css_ai,
        ),
    }


def build_blog_card_svg(mode: str, data: Dict[str, Any]) -> str:
    p = palette(mode)
    posts = data.get("blog_posts") or [
        {"date": "2026-12-17", "title": "Skills over MCP 实战：给 MCP Server 加载 SKILL.md"},
        {"date": "2026-12-15", "title": "CVE-2026-59414 排查：Actuator 路径末尾斜杠授权绕过"},
        {"date": "2026-12-14", "title": "GD32H727 发布后，振动节点还要不要上 STM32H7"},
        {"date": "2026-12-13", "title": "Vite 开发服务器 RCE 漏洞 CVE-2026-140097 加固实录"},
    ]

    row_nodes = []
    for idx, post in enumerate(posts[:4]):
        y = 58 + idx * 36
        title = truncate_display(post.get("title", ""), 430.0, 12.6)
        date_s = post.get("date", "")
        is_first = idx == 0
        pill_col = p["sakura"] if is_first else p["cyan"]
        row_nodes.append(
            f'<g transform="translate(310, {y})">'
            f'<rect x="0" y="0" width="562" height="30" rx="9" fill="{p["card_inner"]}" stroke="{p["border_soft"]}" stroke-width="1"/>'
            f'<rect x="0" y="7" width="3" height="16" rx="1.5" fill="{pill_col}"/>'
            f'<text x="14" y="19" class="mono" font-size="10.2" font-weight="600" fill="{pill_col}">{escape(date_s)}</text>'
            f'<text x="96" y="19.2" class="sans" font-size="12.2" font-weight="600" fill="{p["ink_sub"]}">{escape(title)}</text>'
            f'<text x="548" y="19" text-anchor="end" class="mono" font-size="11" fill="{p["ink_dim"]}">→</text>'
            f"</g>"
        )
    rows_svg = "\n  ".join(row_nodes)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="218" viewBox="0 0 900 218" fill="none">
  <defs>
    <clipPath id="blog-clip-{mode}">
      <rect x="1" y="1" width="898" height="216" rx="18"/>
    </clipPath>
    <linearGradient id="blog-bg-{mode}" x1="0" y1="0" x2="900" y2="218" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['bg0']}"/>
      <stop offset="100%" stop-color="{p['bg1']}"/>
    </linearGradient>
    <linearGradient id="blog-bar-{mode}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{p['sakura']}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{p['cyan']}" stop-opacity="0.95"/>
      <stop offset="100%" stop-color="{p['sakura']}" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <style><![CDATA[
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes scanTop {{
      0% {{ transform: translateX(-220px); }}
      100% {{ transform: translateX(920px); }}
    }}
    @keyframes pulseDot {{
      0%, 100% {{ opacity: 0.4; }}
      50% {{ opacity: 1; }}
    }}
    .scan-top {{ animation: scanTop 5.4s linear infinite; }}
    .pulse-dot {{ animation: pulseDot 2.2s ease-in-out infinite; }}
  ]]></style>

  <g clip-path="url(#blog-clip-{mode})">
    <rect x="0" y="0" width="900" height="218" fill="url(#blog-bg-{mode})"/>
    <rect class="scan-top" x="0" y="1" width="220" height="2.4" fill="url(#blog-bar-{mode})"/>

    <!-- Left Editorial Summary Column -->
    <rect x="22" y="22" width="268" height="174" rx="14" fill="{p['card']}" stroke="{p['border']}" stroke-width="1"/>
    <circle cx="40" cy="44" r="3.5" fill="{p['sakura']}" class="pulse-dot"/>
    <text x="52" y="48" class="mono" font-size="10.2" font-weight="700" letter-spacing="0.9" fill="{p['sakura']}">DUAL-SITE ECOSYSTEM</text>
    <text x="38" y="80" class="sans" font-size="18.5" font-weight="800" fill="{p['ink']}">双站生态 · 实战笔记</text>
    <text x="38" y="106" class="sans" font-size="11.8" fill="{p['ink_muted']}">门户 sakurajh.xyz + 独立博客</text>
    <text x="38" y="125" class="sans" font-size="11.8" fill="{p['ink_muted']}">2017 起沉淀 109+ 篇工程复盘</text>
    <rect x="38" y="146" width="234" height="32" rx="10" fill="{p['sakura']}" fill-opacity="0.14" stroke="{p['sakura']}" stroke-opacity="0.45" stroke-width="1"/>
    <text x="155" y="166.5" text-anchor="middle" class="mono" font-size="11.2" font-weight="700" fill="{p['sakura']}">sakura.work.gd  ↗</text>

    <!-- Right Header -->
    <text x="310" y="42" class="mono" font-size="11" font-weight="700" letter-spacing="0.8" fill="{p['cyan']}">LATEST RSS FEED</text>
    <text x="872" y="42" text-anchor="end" class="mono" font-size="10" fill="{p['ink_dim']}">AUTO-SYNCED DAILY FROM RSS.XML</text>

    <!-- 4 Latest Blog Posts -->
    {rows_svg}
  </g>
  <rect x="1" y="1" width="898" height="216" rx="18" stroke="{p['border']}" stroke-width="1.2"/>
</svg>
'''


def build_stack_svg(mode: str) -> str:
    p = palette(mode)
    row1 = [
        ("Python", "#38bdf8"),
        ("FastAPI", "#10b981"),
        ("TypeScript", "#818cf8"),
        ("Three.js 3D", "#ff7eb6"),
        ("JavaScript", "#fbbf24"),
        ("Electron", "#22d3ee"),
        ("OpenCV", "#fb7185"),
        ("GROMACS · HPC", "#a78bfa"),
        ("Supabase", "#34d399"),
        ("Vercel", "#94a3b8"),
    ]
    row2 = [
        ("HarmonyOS ArkTS", "#0ea5e9"),
        ("C / STM32", "#34d399"),
        ("OpenMV Vision", "#ff7eb6"),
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
            w = round(max(86.0, measure_text_px(label, 12.0) + 42.0), 1)
            parts.append(
                f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="34" rx="17" '
                f'fill="{p["pill"]}" stroke="{p["border"]}" stroke-width="1"/>'
                f'<circle cx="{x + 16:.1f}" cy="{y + 17}" r="4.2" fill="{color}"/>'
                f'<text x="{x + 28:.1f}" y="{y + 21.2}" class="sans" font-size="12.0" '
                f'font-weight="600" fill="{p["ink_sub"]}">{escape(label)}</text>'
            )
            x += w + gap
        return "\n      ".join(parts), round(x, 1)

    strip1_svg, w1 = build_strip(row1, 48)
    strip2_svg, w2 = build_strip(row2, 94)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="148" viewBox="0 0 900 148" fill="none">
  <defs>
    <clipPath id="stack-clip-{mode}">
      <rect x="2" y="40" width="896" height="100" rx="12"/>
    </clipPath>
    <linearGradient id="stack-bg-{mode}" x1="0" y1="0" x2="900" y2="148" gradientUnits="userSpaceOnUse">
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
    @keyframes marqueeL {{ 0%{{transform:translateX(0px);}} 100%{{transform:translateX(-{w1:.1f}px);}} }}
    @keyframes marqueeR {{ 0%{{transform:translateX(-{w2:.1f}px);}} 100%{{transform:translateX(0px);}} }}
    @keyframes dotPulse {{ 0%,100%{{opacity:0.4;}} 50%{{opacity:1;}} }}
    .track-1 {{ animation: marqueeL 29s linear infinite; }}
    .track-2 {{ animation: marqueeR 33s linear infinite; }}
    .dot-pulse {{ animation: dotPulse 2.4s ease-in-out infinite; }}
  ]]></style>

  <rect x="1" y="1" width="898" height="146" rx="18" fill="url(#stack-bg-{mode})" stroke="{p['border']}" stroke-width="1.2"/>
  <circle class="dot-pulse" cx="24" cy="24" r="3.5" fill="{p['sakura']}"/>
  <text x="36" y="28" class="mono" font-size="11.2" font-weight="700" letter-spacing="0.9" fill="{p['sakura']}">TECH ARSENAL</text>
  <text x="148" y="28" class="sans" font-size="11.8" fill="{p['ink_muted']}">核心技术栈与全链路工具</text>
  <text x="876" y="28" text-anchor="end" class="mono" font-size="10.2" letter-spacing="0.6" fill="{p['ink_dim']}">FULL-STACK · 3D · HPC · EMBEDDED</text>

  <g clip-path="url(#stack-clip-{mode})">
    <g class="track-1">
      <g>{strip1_svg}</g>
      <g transform="translate({w1:.1f}, 0)">{strip1_svg}</g>
    </g>
    <g class="track-2">
      <g>{strip2_svg}</g>
      <g transform="translate({w2:.1f}, 0)">{strip2_svg}</g>
    </g>
    <rect x="2" y="40" width="76" height="100" fill="url(#fade-l-{mode})"/>
    <rect x="822" y="40" width="76" height="100" fill="url(#fade-r-{mode})"/>
  </g>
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
    p = palette(mode)
    public_repos = int(data.get("public_repos", 24))
    stars = int(data.get("stars", 16))
    contribs_year = int(data.get("contributions_year", 110))
    active_days = int(data.get("active_days", 13))
    csdn = data.get("csdn", {})
    csdn_views = int(csdn.get("views", 55660))
    csdn_original = int(csdn.get("original", 100))
    csdn_fans = int(csdn.get("fans", 409))
    updated_date = data.get("updated_date", dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d"))

    # Integrated top metric strip (5 airy columns with sleek hairline separators)
    metrics = [
        ("开源仓库", f"{public_repos}", "Public Repos", p["sakura"]),
        ("累计获赞", f"{stars} ★", "GitHub Stars", p["gold"]),
        ("年度活跃", f"{contribs_year}", f"{active_days} 天活跃", p["violet"]),
        ("CSDN 阅读", fmt_compact_num(csdn_views), f"{csdn_original} 原创 · {csdn_fans} 粉", p["coral"]),
        ("独立博客", f"{BLOG_BASE_POST_COUNT}+", "sakura.work.gd", p["cyan"]),
    ]
    metric_nodes = []
    col_w = 852.0 / len(metrics)
    for i, (lab, val, sub, acc) in enumerate(metrics):
        cx = 24.0 + i * col_w
        if i > 0:
            metric_nodes.append(
                f'<line x1="{cx:.1f}" y1="62" x2="{cx:.1f}" y2="112" stroke="{p["border_soft"]}" stroke-width="1"/>'
            )
        metric_nodes.append(
            f'<circle cx="{cx + 18:.1f}" cy="66" r="3" fill="{acc}"/>'
            f'<text x="{cx + 28:.1f}" y="70" class="sans" font-size="10.8" font-weight="600" fill="{p["ink_muted"]}">{escape(lab)}</text>'
            f'<text x="{cx + 18:.1f}" y="98" class="mono" font-size="22.5" font-weight="800" fill="{p["ink"]}">{escape(val)}</text>'
            f'<text x="{cx + 18:.1f}" y="114" class="sans" font-size="10.0" fill="{p["ink_dim"]}">{escape(sub)}</text>'
        )
    metrics_svg = "\n  ".join(metric_nodes)

    # Bottom-Left: Animated Radial Donut Gauge for Top 5 Languages
    top_langs = data.get("top_langs") or [
        {"name": "Python", "pct": 25.5, "color": "#38bdf8"},
        {"name": "HTML", "pct": 23.3, "color": "#ff7eb6"},
        {"name": "TypeScript", "pct": 19.3, "color": "#818cf8"},
        {"name": "JavaScript", "pct": 16.6, "color": "#fbbf24"},
        {"name": "Java", "pct": 5.8, "color": "#fb923c"},
    ]
    top5 = top_langs[:5]
    total_top5 = sum(float(x.get("pct", 0.0)) for x in top5) or 100.0
    radius = 50.0
    circumference = 2.0 * math.pi * radius
    arc_nodes = []
    legend_nodes = []
    offset_acc = 0.0
    for idx, item in enumerate(top5):
        pct = float(item.get("pct", 0.0))
        frac = pct / total_top5
        seg_len = max(6.0, circumference * frac - 4.0)
        col = item.get("color") or p["sakura"]
        raw_name = item.get("name", "Code")
        disp = "HTML / 3D" if raw_name == "HTML" else raw_name

        arc_nodes.append(
            f'<circle cx="114" cy="222" r="{radius:.1f}" fill="none" stroke="{col}" '
            f'stroke-width="11" stroke-linecap="round" '
            f'stroke-dasharray="{seg_len:.2f} {circumference:.2f}" '
            f'stroke-dashoffset="{-offset_acc:.2f}" transform="rotate(-90 114 222)"/>'
        )
        offset_acc += circumference * frac

        ly = 183 + idx * 21
        legend_nodes.append(
            f'<circle cx="204" cy="{ly - 3.5}" r="4" fill="{col}"/>'
            f'<text x="216" y="{ly}" class="sans" font-size="11.8" font-weight="600" fill="{p["ink_sub"]}">{escape(disp)}</text>'
            f'<text x="418" y="{ly}" text-anchor="end" class="mono" font-size="11.2" font-weight="700" fill="{p["ink_muted"]}">{pct:.1f}%</text>'
        )
    arcs_svg = "\n    ".join(arc_nodes)
    legend_svg = "\n    ".join(legend_nodes)

    # Bottom-Right: 12-Month Activity Wave
    series = (data.get("monthly_series") or [])[-12:]
    if not series:
        series = [{"month": f"2026-{m:02d}", "label": f"{m:02d}月", "count": c} for m, c in enumerate([23, 0, 0, 0, 12, 0, 0, 0, 0, 59, 10, 6], 1)]
    max_val = max((int(m.get("count", 0)) for m in series), default=1) or 1
    peak_entry = max(series, key=lambda m: int(m.get("count", 0)))
    peak_label = f"Peak {peak_entry['month'][5:]}月 · {peak_entry['count']}"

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
        cnt = int(m.get("count", 0))
        if cnt > 0:
            wave_nodes.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.4" fill="{p["card"]}" '
                f'stroke="{p["sakura"]}" stroke-width="2"/>'
            )
        wave_nodes.append(
            f'<text x="{px:.1f}" y="284" text-anchor="middle" class="mono" font-size="9.2" '
            f'fill="{p["ink_dim"]}">{escape(m["month"][5:])}</text>'
        )
    wave_markers_svg = "\n    ".join(wave_nodes)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="320" viewBox="0 0 900 320" fill="none">
  <defs>
    <linearGradient id="tel-bg-{mode}" x1="0" y1="0" x2="900" y2="320" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['bg0']}"/>
      <stop offset="100%" stop-color="{p['bg1']}"/>
    </linearGradient>
    <linearGradient id="wave-stroke-{mode}" x1="480" y1="0" x2="852" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['cyan']}"/>
      <stop offset="50%" stop-color="{p['violet']}"/>
      <stop offset="100%" stop-color="{p['sakura']}"/>
    </linearGradient>
    <linearGradient id="wave-fill-{mode}" x1="0" y1="188" x2="0" y2="268" gradientUnits="userSpaceOnUse">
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
    @keyframes kpiBlink {{ 0%,100%{{opacity:0.4;}} 50%{{opacity:1;}} }}
    @keyframes radarSpin {{ 0%{{transform:rotate(0deg);}} 100%{{transform:rotate(360deg);}} }}
    @keyframes waveFlow {{ 0%{{stroke-dashoffset:620;}} 100%{{stroke-dashoffset:0;}} }}
    .kpi-dot {{ animation: kpiBlink 2.6s ease-in-out infinite; }}
    .radar-spin {{ transform-origin: 114px 222px; animation: radarSpin 22s linear infinite; }}
    .wave-pulse {{ stroke-dasharray: 85 535; animation: waveFlow 4.8s linear infinite; }}
  ]]></style>

  <rect x="1" y="1" width="898" height="318" rx="18" fill="url(#tel-bg-{mode})" stroke="{p['border']}" stroke-width="1.2"/>

  <!-- Header -->
  <circle cx="28" cy="27" r="4" fill="{p['emerald']}" class="kpi-dot"/>
  <text x="40" y="31" class="mono" font-size="11.2" font-weight="700" letter-spacing="0.9" fill="{p['ink']}">MISSION TELEMETRY</text>
  <text x="190" y="31" class="sans" font-size="11.8" fill="{p['ink_muted']}">多平台实时开发与创作数据驾驶舱</text>
  <text x="876" y="31" text-anchor="end" class="mono" font-size="10.2" fill="{p['ink_dim']}">SYNCED · {escape(updated_date)} UTC+8</text>

  <!-- Unified Sleek Top Metric Ribbon -->
  <rect x="24" y="48" width="852" height="78" rx="14" fill="{p['card']}" stroke="{p['border']}" stroke-width="1"/>
  {metrics_svg}

  <!-- Bottom-Left: Holographic Radial Language Orbit -->
  <rect x="24" y="140" width="418" height="158" rx="14" fill="{p['card']}" stroke="{p['border']}" stroke-width="1"/>
  <text x="42" y="161" class="mono" font-size="10.5" font-weight="700" letter-spacing="0.8" fill="{p['sakura']}">LANGUAGE ORBIT</text>
  <text x="422" y="161" text-anchor="end" class="sans" font-size="10.5" fill="{p['ink_dim']}">原创项目语言占比</text>
  <!-- Rotating Outer Radar Ring + Donut -->
  <circle class="radar-spin" cx="114" cy="222" r="61" stroke="{p['border']}" stroke-width="1" stroke-dasharray="6 5 2 5"/>
  <circle cx="114" cy="222" r="{radius:.1f}" fill="none" stroke="{p['track']}" stroke-width="11"/>
  <g>{arcs_svg}</g>
  <text x="114" y="219" text-anchor="middle" class="mono" font-size="16" font-weight="800" fill="{p['ink']}">5+</text>
  <text x="114" y="234" text-anchor="middle" class="mono" font-size="8.6" letter-spacing="0.8" fill="{p['ink_dim']}">STACKS</text>
  <g>{legend_svg}</g>

  <!-- Bottom-Right: 12-Month Activity Pulse -->
  <rect x="458" y="140" width="418" height="158" rx="14" fill="{p['card']}" stroke="{p['border']}" stroke-width="1"/>
  <text x="476" y="161" class="mono" font-size="10.5" font-weight="700" letter-spacing="0.8" fill="{p['cyan']}">ACTIVITY PULSE</text>
  <rect x="754" y="148" width="106" height="20" rx="10" fill="{p['sakura']}" fill-opacity="0.14"/>
  <text x="807" y="161.5" text-anchor="middle" class="mono" font-size="10" font-weight="700" fill="{p['sakura']}">{escape(peak_label)}</text>

  <line x1="478" y1="188" x2="856" y2="188" stroke="{p['border_soft']}" stroke-width="1" stroke-dasharray="3 4"/>
  <line x1="478" y1="227" x2="856" y2="227" stroke="{p['border_soft']}" stroke-width="1" stroke-dasharray="3 4"/>
  <line x1="478" y1="266" x2="856" y2="266" stroke="{p['border']}" stroke-width="1"/>

  <path d="{area_d}" fill="url(#wave-fill-{mode})"/>
  <path d="{curve_d}" stroke="url(#wave-stroke-{mode})" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" fill="none" opacity="0.90"/>
  <path class="wave-pulse" d="{curve_d}" stroke="#ffffff" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" fill="none" opacity="0.72"/>
  <g>{wave_markers_svg}</g>
  <g>
    <circle cx="0" cy="0" r="9.5" fill="url(#orb-glow-{mode})"/>
    <circle cx="0" cy="0" r="3.2" fill="#ffffff" stroke="{p['sakura']}" stroke-width="1.6"/>
    <animateMotion dur="6.5s" repeatCount="indefinite" rotate="auto">
      <mpath href="#activity-curve-{mode}"/>
    </animateMotion>
  </g>
</svg>
'''


def build_divider_svg(mode: str) -> str:
    p = palette(mode)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="26" viewBox="0 0 900 26" fill="none">
  <defs>
    <linearGradient id="div-line-{mode}" x1="20" y1="13" x2="880" y2="13" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['border']}" stop-opacity="0"/>
      <stop offset="22%" stop-color="{p['border']}" stop-opacity="0.8"/>
      <stop offset="50%" stop-color="{p['sakura']}" stop-opacity="0.7"/>
      <stop offset="78%" stop-color="{p['border']}" stop-opacity="0.8"/>
      <stop offset="100%" stop-color="{p['border']}" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="div-beam-{mode}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{p['sakura']}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{p['cyan']}" stop-opacity="1"/>
      <stop offset="100%" stop-color="{p['sakura']}" stop-opacity="0"/>
    </linearGradient>
    <clipPath id="div-clip-{mode}"><rect x="20" y="10" width="860" height="6"/></clipPath>
  </defs>
  <style><![CDATA[
    @keyframes scanBeam {{ 0%{{transform:translateX(-180px);}} 100%{{transform:translateX(920px);}} }}
    @keyframes slowSpin {{ 0%{{transform:rotate(0deg);}} 100%{{transform:rotate(360deg);}} }}
    .scan-beam {{ animation: scanBeam 4.2s cubic-bezier(0.4,0,0.2,1) infinite; }}
    .sakura-spin {{ transform-origin: 450px 13px; animation: slowSpin 16s linear infinite; }}
  ]]></style>
  <line x1="20" y1="13" x2="880" y2="13" stroke="url(#div-line-{mode})" stroke-width="1.1"/>
  <g clip-path="url(#div-clip-{mode})">
    <rect class="scan-beam" x="0" y="12" width="180" height="2" rx="1" fill="url(#div-beam-{mode})"/>
  </g>
  <circle cx="450" cy="13" r="10.5" fill="{p['bg0']}" stroke="{p['border']}" stroke-width="1"/>
  <g class="sakura-spin">
    {blossom_cluster(450, 13, 6.2, p['sakura'], p['cyan'], 0)}
  </g>
</svg>
'''


def build_footer_svg(mode: str) -> str:
    p = palette(mode)
    wave1 = "M0,62 Q112.5,28 225,62 T450,62 T675,62 T900,62 T1125,62 T1350,62 L1350,136 L0,136 Z"
    wave2 = "M0,78 Q112.5,108 225,78 T450,78 T675,78 T900,78 T1125,78 T1350,78 L1350,136 L0,136 Z"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="134" viewBox="0 0 900 134" fill="none">
  <defs>
    <clipPath id="ft-clip-{mode}"><rect x="1" y="1" width="898" height="132" rx="20"/></clipPath>
    <linearGradient id="ft-bg-{mode}" x1="0" y1="0" x2="900" y2="134" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['sky0']}"/>
      <stop offset="50%" stop-color="{p['sky1']}"/>
      <stop offset="100%" stop-color="{p['sky2']}"/>
    </linearGradient>
    <linearGradient id="ft-w1-{mode}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{p['sakura']}" stop-opacity="0.25"/>
      <stop offset="50%" stop-color="{p['violet']}" stop-opacity="0.22"/>
      <stop offset="100%" stop-color="{p['cyan']}" stop-opacity="0.25"/>
    </linearGradient>
    <linearGradient id="ft-w2-{mode}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{p['cyan']}" stop-opacity="0.20"/>
      <stop offset="50%" stop-color="{p['sakura']}" stop-opacity="0.22"/>
      <stop offset="100%" stop-color="{p['violet']}" stop-opacity="0.20"/>
    </linearGradient>
    <linearGradient id="ft-text-{mode}" x1="270" y1="0" x2="630" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['sakura']}"/>
      <stop offset="50%" stop-color="{p['violet']}"/>
      <stop offset="100%" stop-color="{p['cyan']}"/>
    </linearGradient>
  </defs>
  <style><![CDATA[
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes waveA {{ 0%{{transform:translateX(0px);}} 100%{{transform:translateX(-450px);}} }}
    @keyframes waveB {{ 0%{{transform:translateX(-450px);}} 100%{{transform:translateX(0px);}} }}
    @keyframes tw {{ 0%,100%{{opacity:0.25;}} 50%{{opacity:0.95;}} }}
    .wave-a {{ animation: waveA 11s linear infinite; }}
    .wave-b {{ animation: waveB 15s linear infinite; }}
    .tw1 {{ animation: tw 3.0s ease-in-out infinite; }}
    .tw2 {{ animation: tw 3.8s ease-in-out -1.3s infinite; }}
  ]]></style>
  <g clip-path="url(#ft-clip-{mode})">
    <rect x="0" y="0" width="900" height="134" fill="url(#ft-bg-{mode})"/>
    <path class="wave-a" d="{wave1}" fill="url(#ft-w1-{mode})"/>
    <path class="wave-b" d="{wave2}" fill="url(#ft-w2-{mode})"/>
    <!-- Decorative Crescent Moon & Blossoms -->
    <path d="M96,30 A14,14 0 1,0 112,48 A11,11 0 1,1 96,30 Z" fill="{p['sakura_hi']}" opacity="0.45"/>
    {blossom_cluster(816, 36, 9.0, p['blossom_fill'], p['blossom_center'], 18)}
    {blossom_cluster(842, 54, 6.5, p['sakura_hi'], p['blossom_center'], -22)}
    <circle class="tw1" cx="156" cy="36" r="1.8" fill="{p['sakura']}"/>
    <circle class="tw2" cx="242" cy="52" r="1.4" fill="{p['cyan']}"/>
    <circle class="tw1" cx="678" cy="32" r="1.8" fill="{p['violet']}"/>
    <circle class="tw2" cx="754" cy="48" r="1.5" fill="{p['sakura']}"/>

    <text x="450" y="56" text-anchor="middle" class="sans" font-size="19" font-weight="800" fill="url(#ft-text-{mode})">保持好奇，持续动手 · Keep Coding ✦</text>
    <text x="450" y="84" text-anchor="middle" class="mono" font-size="11.2" fill="{p['ink_muted']}">sakurajh.xyz  ·  sakura.work.gd  ·  Auto-refreshed daily via GitHub Actions</text>
    <text x="450" y="108" text-anchor="middle" class="mono" font-size="9.6" letter-spacing="0.8" fill="{p['ink_dim']}">CRAFTED FOR SAKURAJH // NIGHT SAKURA HORIZON</text>
  </g>
  <rect x="1" y="1" width="898" height="132" rx="20" stroke="{p['border']}" stroke-width="1.2"/>
</svg>
'''


def build_dock_buttons(mode: str, data: Dict[str, Any]) -> Dict[str, str]:
    p = palette(mode)
    csdn_views = fmt_compact_num(int(data.get("csdn", {}).get("views", 55660)))

    icon_portal = f'<circle cx="10" cy="10" r="8" stroke="{p["sakura"]}" stroke-width="1.8"/><polygon points="10,4.5 13.5,10 10,15.5 6.5,10" fill="{p["sakura"]}"/>'
    icon_blog = f'<path d="M3,4.5 C5.5,3.5 8,3.5 10,5 C12,3.5 14.5,3.5 17,4.5 V15.5 C14.5,14.5 12,14.5 10,16 C8,14.5 5.5,14.5 3,15.5 Z" stroke="{p["indigo"]}" stroke-width="1.7" stroke-linejoin="round"/><line x1="10" y1="5" x2="10" y2="16" stroke="{p["indigo"]}" stroke-width="1.4"/>'
    icon_csdn = f'<path d="M10,2.5 L12.2,7.4 L17.5,8 L13.5,11.6 L14.7,17 L10,14.2 L5.3,17 L6.5,11.6 L2.5,8 L7.8,7.4 Z" stroke="{p["cyan"]}" stroke-width="1.6" stroke-linejoin="round" fill="{p["cyan"]}" fill-opacity="0.25"/>'
    icon_email = f'<rect x="2.5" y="4.5" width="15" height="11" rx="2.2" stroke="{p["emerald"]}" stroke-width="1.7"/><path d="M3.5,6 L10,11 L16.5,6" stroke="{p["emerald"]}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>'

    return {
        f"btn-portal-{mode}.svg": build_dock_button_svg(
            mode, "portal", "项目门户", "sakurajh.xyz", p["sakura"], icon_portal, 0.0
        ),
        f"btn-blog-{mode}.svg": build_dock_button_svg(
            mode, "blog", f"实战博客 · {BLOG_BASE_POST_COUNT}+", "sakura.work.gd", p["indigo"], icon_blog, 1.4
        ),
        f"btn-csdn-{mode}.svg": build_dock_button_svg(
            mode, "csdn", f"CSDN · {csdn_views}+", "Sakura_j_h_", p["cyan"], icon_csdn, 2.8
        ),
        f"btn-email-{mode}.svg": build_dock_button_svg(
            mode, "email", "联系我 · Email", "1853525104@qq.com", p["emerald"], icon_email, 4.2
        ),
    }


def sync_readme_blog_posts(posts: List[Dict[str, str]]) -> None:
    if not README_PATH.exists() or not posts:
        return
    text = README_PATH.read_text(encoding="utf-8")
    start_tag = "<!-- BLOG-POSTS:START -->"
    end_tag = "<!-- BLOG-POSTS:END -->"
    if start_tag not in text or end_tag not in text:
        return

    lines = [
        f'  <sub><code>{escape(p["date"])}</code> · <a href="{escape(p["link"])}"><b>{escape(p["title"])}</b></a></sub><br/>'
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
    """Use versioned raw.githubusercontent.com URLs so GitHub CDN & browser caches update immediately."""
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
    avatar_uri = load_avatar_data_uri()

    data = fetch_github_core(token, cache)
    data = fetch_github_contributions(data)
    posts = fetch_blog_posts(data.get("blog_posts") or [])
    data["csdn"] = csdn
    data["blog_posts"] = posts
    data["updated_date"] = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d")

    CACHE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    outputs: Dict[str, str] = {}
    for mode in ("dark", "light"):
        outputs[f"hero-{mode}.svg"] = build_hero_svg(mode, data, avatar_uri)
        outputs.update(build_dock_buttons(mode, data))
        outputs.update(build_feature_cards(mode))
        outputs[f"card-blog-{mode}.svg"] = build_blog_card_svg(mode, data)
        outputs[f"stack-{mode}.svg"] = build_stack_svg(mode)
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
    print(f"[ok] Generated {len(outputs)} animated v2 SVGs in {ASSETS_DIR}")
    print(
        f"[ok] Stats: repos={data.get('public_repos')}, stars={data.get('stars')}, "
        f"contribs_year={data.get('contributions_year')}, csdn_views={csdn.get('views')}, "
        f"blog_posts={len(posts)}, avatar_embedded={bool(avatar_uri)}"
    )


if __name__ == "__main__":
    main()
