#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate understated, architectural monochrome harmonic-wave SVGs and sync blog RSS."""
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

FONT_SANS = (
    "-apple-system, BlinkMacSystemFont, 'SF Pro Display', 'Inter', "
    "'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', 'Segoe UI', sans-serif"
)
FONT_SERIF = (
    "'Georgia', 'Songti SC', 'STSong', 'Noto Serif CJK SC', serif"
)
FONT_MONO = (
    "'SF Mono', ui-monospace, SFMono-Regular, 'JetBrains Mono', Menlo, Consolas, monospace"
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


def palette(mode: str) -> Dict[str, str]:
    if mode == "dark":
        return {
            "page": "#0d1117",
            "bg0": "#0e1218",
            "bg1": "#121720",
            "surface": "#11161e",
            "ink": "#f0f3f6",
            "ink_mid": "#c9d1d9",
            "ink_sub": "#8b949e",
            "ink_dim": "#636c76",
            "border": "#242b35",
            "rule": "#1d232c",
            "wave_hi": "#d0d7de",
            "wave_mid": "#8b949e",
            "wave_lo": "#484f58",
            "accent": "#c8b39a",  # Understated warm titanium / champagne ash
            "bar_shades": ["#d8dee6", "#a7b1be", "#7c8694", "#57606a", "#3d444d"],
        }
    return {
        "page": "#ffffff",
        "bg0": "#fbfbfc",
        "bg1": "#f5f6f8",
        "surface": "#fafafa",
        "ink": "#141619",
        "ink_mid": "#32383f",
        "ink_sub": "#59636e",
        "ink_dim": "#818b98",
        "border": "#dfe3e8",
        "rule": "#eaeef2",
        "wave_hi": "#24292f",
        "wave_mid": "#57606a",
        "wave_lo": "#9ca3af",
        "accent": "#8c745c",  # Understated warm bronze ink
        "bar_shades": ["#1f2328", "#4b5563", "#76808c", "#a3acb8", "#cdd4dc"],
    }


def build_periodic_harmonic_path(
    y_base: float,
    amp1: float,
    amp2: float,
    phase1: float,
    phase2: float,
    period: float = 450.0,
    total_w: float = 1350.0,
    step: float = 15.0,
) -> str:
    """Build a mathematically exact periodic harmonic curve tiled cleanly across total_w."""
    pts: List[Tuple[float, float]] = []
    x = 0.0
    while x <= total_w + 0.1:
        t = (2.0 * math.pi * x) / period
        y = y_base + amp1 * math.sin(t + phase1) + amp2 * math.sin(2.0 * t + phase2)
        pts.append((x, y))
        x += step
    cmds = [f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"]
    for i in range(1, len(pts)):
        prev_x, prev_y = pts[i - 1]
        cur_x, cur_y = pts[i]
        mx = (prev_x + cur_x) / 2.0
        my = (prev_y + cur_y) / 2.0
        cmds.append(f"Q{prev_x:.1f},{prev_y:.1f} {mx:.1f},{my:.1f}")
    cmds.append(f"L{pts[-1][0]:.1f},{pts[-1][1]:.1f}")
    return " ".join(cmds)


def build_hero_svg(mode: str, data: Dict[str, Any]) -> str:
    """Architectural monochrome hero with 18 layered harmonic moire silk waves."""
    p = palette(mode)
    public_repos = int(data.get("public_repos", 24))
    csdn_views = fmt_compact_num(int(data.get("csdn", {}).get("views", 55660)))

    # Three opposing wave strata creating genuine serene moire silk motion
    group_a = []
    for i in range(6):
        d = build_periodic_harmonic_path(
            y_base=112 + i * 16.5,
            amp1=24 + i * 2.2,
            amp2=7.5 + (i % 3) * 2.5,
            phase1=i * 0.42,
            phase2=i * 0.78,
        )
        op = 0.16 + (5 - abs(i - 2.5)) * 0.068
        sw = 0.95 if i != 2 else 1.35
        col = p["accent"] if i == 2 else p["wave_hi"]
        group_a.append(f'<path d="{d}" stroke="{col}" stroke-width="{sw:.2f}" opacity="{op:.2f}" fill="none"/>')

    group_b = []
    for i in range(6):
        d = build_periodic_harmonic_path(
            y_base=122 + i * 15.0,
            amp1=19 + i * 1.8,
            amp2=6.0 + (i % 2) * 3.0,
            phase1=1.4 + i * 0.36,
            phase2=0.5 + i * 0.65,
        )
        op = 0.11 + (5 - abs(i - 2.5)) * 0.042
        group_b.append(f'<path d="{d}" stroke="{p["wave_mid"]}" stroke-width="0.85" opacity="{op:.2f}" fill="none"/>')

    group_c = []
    for i in range(5):
        d = build_periodic_harmonic_path(
            y_base=98 + i * 21.0,
            amp1=30 - i * 2.0,
            amp2=9.0,
            phase1=2.6 + i * 0.50,
            phase2=1.9 + i * 0.40,
        )
        op = 0.09 + (4 - abs(i - 2.0)) * 0.030
        group_c.append(f'<path d="{d}" stroke="{p["wave_lo"]}" stroke-width="0.75" opacity="{op:.2f}" fill="none"/>')

    waves_a = "\n        ".join(group_a)
    waves_b = "\n        ".join(group_b)
    waves_c = "\n        ".join(group_c)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="272" viewBox="0 0 900 272" fill="none">
  <defs>
    <clipPath id="hero-clip-{mode}">
      <rect x="0.5" y="0.5" width="899" height="271" rx="10"/>
    </clipPath>
    <linearGradient id="hero-bg-{mode}" x1="0" y1="0" x2="900" y2="272" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['bg0']}"/>
      <stop offset="100%" stop-color="{p['bg1']}"/>
    </linearGradient>
    <!-- Smooth left-side mask so waves dissolve softly behind typography -->
    <linearGradient id="wave-mask-grad-{mode}" x1="0" y1="0" x2="900" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#000000" stop-opacity="0.06"/>
      <stop offset="32%" stop-color="#ffffff" stop-opacity="0.18"/>
      <stop offset="56%" stop-color="#ffffff" stop-opacity="0.85"/>
      <stop offset="92%" stop-color="#ffffff" stop-opacity="0.95"/>
      <stop offset="100%" stop-color="#000000" stop-opacity="0.10"/>
    </linearGradient>
    <mask id="wave-mask-{mode}">
      <rect x="0" y="0" width="900" height="272" fill="url(#wave-mask-grad-{mode})"/>
    </mask>
    <linearGradient id="accent-line-{mode}" x1="44" y1="0" x2="220" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['accent']}" stop-opacity="0.9"/>
      <stop offset="100%" stop-color="{p['accent']}" stop-opacity="0"/>
    </linearGradient>
  </defs>

  <style><![CDATA[
    .sans {{ font-family: {FONT_SANS}; }}
    .serif {{ font-family: {FONT_SERIF}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    @keyframes driftLeftA {{
      0% {{ transform: translateX(0px); }}
      100% {{ transform: translateX(-450px); }}
    }}
    @keyframes driftRightB {{
      0% {{ transform: translateX(-450px); }}
      100% {{ transform: translateX(0px); }}
    }}
    @keyframes driftLeftC {{
      0% {{ transform: translateX(0px); }}
      100% {{ transform: translateX(-450px); }}
    }}
    @keyframes quietPulse {{
      0%, 100% {{ opacity: 0.35; }}
      50% {{ opacity: 0.95; }}
    }}
    .strata-a {{ animation: driftLeftA 24s linear infinite; }}
    .strata-b {{ animation: driftRightB 32s linear infinite; }}
    .strata-c {{ animation: driftLeftC 42s linear infinite; }}
    .quiet-dot {{ animation: quietPulse 4s ease-in-out infinite; }}
  ]]></style>

  <g clip-path="url(#hero-clip-{mode})">
    <rect x="0" y="0" width="900" height="272" fill="url(#hero-bg-{mode})"/>

    <!-- Serene Layered Parametric Harmonic Silk Waves -->
    <g mask="url(#wave-mask-{mode})">
      <g class="strata-c">
        {waves_c}
      </g>
      <g class="strata-b">
        {waves_b}
      </g>
      <g class="strata-a">
        {waves_a}
      </g>
    </g>

    <!-- Quiet Architectural Corner Index -->
    <circle class="quiet-dot" cx="48" cy="46" r="2.6" fill="{p['accent']}"/>
    <text x="61" y="50" class="mono" font-size="10.8" letter-spacing="2.4" fill="{p['ink_dim']}">SAKURAJH  /  XI'AN</text>
    <text x="856" y="50" text-anchor="end" class="mono" font-size="10.2" letter-spacing="1.6" fill="{p['ink_dim']}">EST. 2017</text>

    <!-- Editorial Contrast Lockup: Authoritative Bold CN + Ultra-Light Latin -->
    <text x="44" y="118" class="sans" font-size="46" font-weight="700" letter-spacing="-0.5" fill="{p['ink']}">小赵</text>
    <text x="152" y="118" class="sans" font-size="36" font-weight="300" letter-spacing="0.4" fill="{p['ink_sub']}">sakurajh</text>

    <!-- Whisper-thin warm metallic accent rule -->
    <rect x="44" y="135" width="176" height="1.2" fill="url(#accent-line-{mode})"/>

    <!-- Calm, Composed Positioning -->
    <text x="44" y="166" class="sans" font-size="14.8" font-weight="400" letter-spacing="0.3" fill="{p['ink_mid']}">三维可视化 · 科学计算工具 · 全栈与嵌入式工程</text>
    <text x="44" y="193" class="serif" font-size="13.2" fill="{p['ink_dim']}">不必仰望别人，自己亦是风景。</text>

    <!-- Architectural Footer Bar Inside Hero -->
    <line x1="44" y1="224" x2="856" y2="224" stroke="{p['rule']}" stroke-width="1"/>
    <text x="44" y="248" class="mono" font-size="10.8" letter-spacing="0.6" fill="{p['ink_sub']}">sakurajh.xyz   ·   sakura.work.gd   ·   1853525104@qq.com</text>
    <text x="856" y="248" text-anchor="end" class="mono" font-size="10.5" letter-spacing="0.8" fill="{p['ink_dim']}">{public_repos} REPOS  ·  {BLOG_BASE_POST_COUNT}+ NOTES  ·  CSDN {csdn_views}</text>
  </g>

  <!-- Crisp 1px Architectural Frame -->
  <rect x="0.5" y="0.5" width="899" height="271" rx="10" stroke="{p['border']}" stroke-width="1"/>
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


def build_overview_svg(mode: str, data: Dict[str, Any]) -> str:
    """Swiss monochrome architectural overview strip (clean numbers + silver curve + 3px lang bar)."""
    p = palette(mode)
    shades = p["bar_shades"]

    public_repos = int(data.get("public_repos", 24))
    stars = int(data.get("stars", 16))
    contribs_year = int(data.get("contributions_year", 112))
    csdn = data.get("csdn", {})
    csdn_views = fmt_compact_num(int(csdn.get("views", 55660)))
    csdn_original = int(csdn.get("original", 100))
    csdn_fans = int(csdn.get("fans", 409))
    updated_date = data.get("updated_date", dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d"))

    # Left 2x2 Swiss Typographic Metrics
    quads = [
        (36, 46, f"{public_repos}", f"开源仓库 · {stars} Stars"),
        (246, 46, f"{contribs_year}", "近一年贡献提交"),
        (36, 104, f"{csdn_views}", f"CSDN 阅读 · {csdn_original} 原创 / {csdn_fans} 粉"),
        (246, 104, f"{BLOG_BASE_POST_COUNT}+", "独立技术笔记 · sakura.work.gd"),
    ]
    quad_nodes = []
    for x, y, val, sub in quads:
        quad_nodes.append(
            f'<text x="{x}" y="{y}" class="mono" font-size="22" font-weight="600" fill="{p["ink"]}">{escape(val)}</text>'
            f'<text x="{x}" y="{y + 18}" class="sans" font-size="11.0" fill="{p["ink_sub"]}">{escape(sub)}</text>'
        )
    quads_svg = "\n  ".join(quad_nodes)

    # Right 12-Month Monochrome Silver Activity Curve
    series = (data.get("monthly_series") or [])[-12:]
    if not series:
        series = [{"month": f"2026-{m:02d}", "count": c} for m, c in enumerate([23, 0, 0, 0, 12, 0, 0, 0, 0, 59, 10, 6], 1)]
    max_val = max((int(m.get("count", 0)) for m in series), default=1) or 1
    peak_entry = max(series, key=lambda m: int(m.get("count", 0)))
    peak_text = f"PEAK {peak_entry['month'][5:]}M · {peak_entry['count']}"

    gx0, gx1 = 486.0, 864.0
    gy_top, gy_bot = 52.0, 104.0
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
    ticks_svg = "\n    ".join(
        f'<text x="{px:.1f}" y="121" text-anchor="middle" class="mono" font-size="9.0" fill="{p["ink_dim"]}">{escape(m["month"][5:])}</text>'
        for (px, _), m in zip(pts, series)
    )

    # Bottom 3px Ultra-Refined Monochrome Proportional Language Bar
    top_langs = (data.get("top_langs") or [
        {"name": "Python", "pct": 25.5},
        {"name": "HTML", "pct": 23.3},
        {"name": "TypeScript", "pct": 19.3},
        {"name": "JavaScript", "pct": 16.6},
        {"name": "Java", "pct": 5.8},
    ])[:5]
    total_pct = sum(float(x.get("pct", 0.0)) for x in top_langs) or 100.0
    bx = 36.0
    bw = 828.0
    seg_nodes = []
    leg_parts = []
    for idx, item in enumerate(top_langs):
        raw_name = item.get("name", "Code")
        disp = "HTML / 3D" if raw_name == "HTML" else raw_name
        pct = float(item.get("pct", 0.0))
        sw = bw * (pct / total_pct)
        gap = 3.0 if idx < len(top_langs) - 1 else 0.0
        col = shades[idx % len(shades)]
        seg_nodes.append(
            f'<rect x="{bx:.1f}" y="144" width="{max(4.0, sw - gap):.1f}" height="3.2" rx="1.6" fill="{col}"/>'
        )
        bx += sw
        lx = 36 + idx * 144
        leg_parts.append(
            f'<rect x="{lx}" y="159" width="7" height="7" rx="1.5" fill="{col}"/>'
            f'<text x="{lx + 13}" y="166" class="mono" font-size="10.2" fill="{p["ink_sub"]}">{escape(disp)} <tspan fill="{p["ink_dim"]}">{pct:.1f}%</tspan></text>'
        )
    segs_svg = "\n  ".join(seg_nodes)
    legs_svg = "\n  ".join(leg_parts)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="184" viewBox="0 0 900 184" fill="none">
  <defs>
    <linearGradient id="ov-bg-{mode}" x1="0" y1="0" x2="900" y2="184" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['bg0']}"/>
      <stop offset="100%" stop-color="{p['bg1']}"/>
    </linearGradient>
    <linearGradient id="ov-fill-{mode}" x1="0" y1="50" x2="0" y2="106" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{p['wave_hi']}" stop-opacity="0.16"/>
      <stop offset="100%" stop-color="{p['wave_hi']}" stop-opacity="0"/>
    </linearGradient>
    <path id="ov-curve-{mode}" d="{curve_d}"/>
  </defs>
  <style><![CDATA[
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
  ]]></style>

  <rect x="0.5" y="0.5" width="899" height="183" rx="10" fill="url(#ov-bg-{mode})" stroke="{p['border']}" stroke-width="1"/>

  <!-- Left 2x2 Architectural Metrics -->
  {quads_svg}

  <!-- Subtle Vertical Hairline -->
  <line x1="454" y1="24" x2="454" y2="122" stroke="{p['rule']}" stroke-width="1"/>

  <!-- Right 12-Month Monochrome Activity Trace -->
  <text x="486" y="34" class="mono" font-size="10.2" letter-spacing="1.4" fill="{p['ink_sub']}">12-MONTH ACTIVITY</text>
  <text x="864" y="34" text-anchor="end" class="mono" font-size="9.8" letter-spacing="0.8" fill="{p['ink_dim']}">{escape(peak_text)}</text>

  <line x1="486" y1="104" x2="864" y2="104" stroke="{p['rule']}" stroke-width="1"/>
  <path d="{area_d}" fill="url(#ov-fill-{mode})"/>
  <path d="{curve_d}" stroke="{p['wave_hi']}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" fill="none" opacity="0.85"/>
  <g>{ticks_svg}</g>

  <!-- Quiet Travelling Silver Point along Curve -->
  <circle r="2.6" fill="{p['accent']}">
    <animateMotion dur="10s" repeatCount="indefinite">
      <mpath href="#ov-curve-{mode}"/>
    </animateMotion>
  </circle>

  <!-- Bottom 3px Monochrome Language Distribution Bar -->
  <line x1="36" y1="133" x2="864" y2="133" stroke="{p['rule']}" stroke-width="1"/>
  {segs_svg}
  {legs_svg}
  <text x="864" y="166" text-anchor="end" class="mono" font-size="9.4" fill="{p['ink_dim']}">SYNCED {escape(updated_date)}</text>
</svg>
'''


def build_footer_svg(mode: str) -> str:
    """Whisper-quiet 3-strand monochrome harmonic footer echoing the Hero."""
    p = palette(mode)
    w1 = build_periodic_harmonic_path(24, 9.0, 2.5, 0.2, 0.8)
    w2 = build_periodic_harmonic_path(27, 7.5, 2.0, 1.5, 1.4)
    w3 = build_periodic_harmonic_path(30, 6.0, 1.8, 2.8, 0.3)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="54" viewBox="0 0 900 54" fill="none">
  <defs>
    <clipPath id="ft-clip-{mode}"><rect x="0" y="0" width="900" height="54"/></clipPath>
    <linearGradient id="ft-mask-g-{mode}" x1="0" y1="0" x2="900" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#000000" stop-opacity="0"/>
      <stop offset="18%" stop-color="#ffffff" stop-opacity="0.85"/>
      <stop offset="82%" stop-color="#ffffff" stop-opacity="0.85"/>
      <stop offset="100%" stop-color="#000000" stop-opacity="0"/>
    </linearGradient>
    <mask id="ft-mask-{mode}">
      <rect x="0" y="0" width="900" height="54" fill="url(#ft-mask-g-{mode})"/>
    </mask>
  </defs>
  <style><![CDATA[
    @keyframes ftL {{ 0%{{transform:translateX(0px);}} 100%{{transform:translateX(-450px);}} }}
    @keyframes ftR {{ 0%{{transform:translateX(-450px);}} 100%{{transform:translateX(0px);}} }}
    .fa {{ animation: ftL 26s linear infinite; }}
    .fb {{ animation: ftR 34s linear infinite; }}
  ]]></style>
  <rect x="0" y="0" width="900" height="54" fill="{p['page']}"/>
  <g clip-path="url(#ft-clip-{mode})" mask="url(#ft-mask-{mode})">
    <path class="fa" d="{w1}" stroke="{p['accent']}" stroke-width="0.95" opacity="0.45" fill="none"/>
    <path class="fb" d="{w2}" stroke="{p['wave_mid']}" stroke-width="0.85" opacity="0.35" fill="none"/>
    <path class="fa" d="{w3}" stroke="{p['wave_lo']}" stroke-width="0.75" opacity="0.28" fill="none"/>
  </g>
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
        f'| `{p["date"]}` | [{p["title"]}]({p["link"]}) |'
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
        "overview-dark.svg": build_overview_svg("dark", data),
        "overview-light.svg": build_overview_svg("light", data),
        "footer-dark.svg": build_footer_svg("dark"),
        "footer-light.svg": build_footer_svg("light"),
    }
    for filename, svg_content in outputs.items():
        (ASSETS_DIR / filename).write_text(svg_content, encoding="utf-8")

    sync_readme_blog_posts(posts)
    print(f"[ok] Generated {len(outputs)} architectural monochrome SVGs in {ASSETS_DIR}")
    print(
        f"[ok] Stats: repos={data.get('public_repos')}, stars={data.get('stars')}, "
        f"contribs_year={data.get('contributions_year')}, csdn_views={csdn.get('views')}, "
        f"blog_posts={len(posts)}"
    )


if __name__ == "__main__":
    main()
