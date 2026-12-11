#!/usr/bin/env python3
"""Generate dual-theme GitHub profile analytics SVGs and sync latest blog posts.

Zero third-party dependencies (Python 3.10+ standard library only).
Reads GitHub GraphQL contribution metrics via GITHUB_TOKEN (or `gh` CLI locally)
and blog posts from https://yeningxue.com/rss.xml.
"""

from __future__ import annotations

import datetime as dt
import email.utils
import html
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

USERNAME = os.environ.get("GITHUB_USERNAME", "laipz8200")
BLOG_RSS_URL = os.environ.get("BLOG_RSS_URL", "https://yeningxue.com/rss.xml")
MAX_BLOG_POSTS = 5
MAX_TOP_REPOS = 5

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
README_PATH = ROOT / "README.md"

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalPullRequestReviewContributions
      totalIssueContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
      commitContributionsByRepository(maxRepositories: 20) {
        repository {
          nameWithOwner
          isPrivate
          primaryLanguage { name }
        }
        contributions { totalCount }
      }
      pullRequestContributionsByRepository(maxRepositories: 20) {
        repository {
          nameWithOwner
          isPrivate
          primaryLanguage { name }
        }
        contributions { totalCount }
      }
    }
  }
}
"""

LANG_COLORS_DARK = {
    "Python": "#7aa2f7",
    "Rust": "#f7768e",
    "Go": "#7dcfff",
    "TypeScript": "#9ece6a",
    "JavaScript": "#e0af68",
    "Astro": "#bb9af7",
    "MDX": "#c0caf5",
    "Swift": "#ff9e64",
}

LANG_COLORS_LIGHT = {
    "Python": "#4f46e5",
    "Rust": "#e11d48",
    "Go": "#0284c7",
    "TypeScript": "#16a34a",
    "JavaScript": "#d97706",
    "Astro": "#7c3aed",
    "MDX": "#475569",
    "Swift": "#ea580c",
}

THEMES = {
    "dark": {
        "bg": "#131624",
        "border": "#292e42",
        "divider": "#22273d",
        "title": "#bb9af7",
        "ink": "#e2e8ff",
        "body": "#c0caf5",
        "muted": "#7982a9",
        "chip_bg": "#1b2034",
        "chip_border": "#2c3350",
        "track": "#1e2338",
        "grid": "#262c44",
        "curve_start": "#bb9af7",
        "curve_mid": "#7aa2f7",
        "curve_end": "#7dcfff",
        "area_top": "#bb9af7",
        "area_top_op": "0.26",
        "area_bot": "#7aa2f7",
        "area_bot_op": "0.0",
        "point_fill": "#131624",
        "peak_ring": "#7dcfff",
        "bar_start": "#bb9af7",
        "bar_end": "#7aa2f7",
        "mix_commits": "#7aa2f7",
        "mix_prs": "#bb9af7",
        "mix_reviews": "#7dcfff",
        "mix_issues": "#9ece6a",
        "lang_colors": LANG_COLORS_DARK,
        "default_lang": "#8994bd",
    },
    "light": {
        "bg": "#f8f9fe",
        "border": "#dfe3f0",
        "divider": "#e5e9f5",
        "title": "#6d28d9",
        "ink": "#1e2030",
        "body": "#334155",
        "muted": "#64748b",
        "chip_bg": "#ffffff",
        "chip_border": "#dfe3f0",
        "track": "#e8ecf8",
        "grid": "#e2e7f4",
        "curve_start": "#7c3aed",
        "curve_mid": "#4f46e5",
        "curve_end": "#0284c7",
        "area_top": "#7c3aed",
        "area_top_op": "0.18",
        "area_bot": "#4f46e5",
        "area_bot_op": "0.0",
        "point_fill": "#ffffff",
        "peak_ring": "#0284c7",
        "bar_start": "#7c3aed",
        "bar_end": "#4f46e5",
        "mix_commits": "#4f46e5",
        "mix_prs": "#7c3aed",
        "mix_reviews": "#0284c7",
        "mix_issues": "#16a34a",
        "lang_colors": LANG_COLORS_LIGHT,
        "default_lang": "#64748b",
    },
}


def fetch_github_data(username: str) -> dict:
    token = os.environ.get("PROFILE_TOKEN") or os.environ.get("GITHUB_TOKEN")
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": username}}).encode("utf-8")

    if token:
        req = urllib.request.Request(
            "https://api.github.com/graphql",
            data=payload,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "User-Agent": f"{username}-profile-generator",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    else:
        proc = subprocess.run(
            ["gh", "api", "graphql", "-f", f"query={GRAPHQL_QUERY}", "-f", f"login={username}"],
            check=True,
            capture_output=True,
            text=True,
        )
        data = json.loads(proc.stdout)

    if "errors" in data:
        raise RuntimeError(f"GitHub GraphQL errors: {data['errors']}")
    return data["data"]["user"]["contributionsCollection"]


def prepare_analytics(collection: dict) -> dict:
    cal = collection["contributionCalendar"]
    total_contributions = cal["totalContributions"]

    days = [
        day
        for week in cal["weeks"]
        for day in week["contributionDays"]
    ]
    active_days = sum(1 for d in days if d["contributionCount"] > 0)

    # Aggregate monthly totals (YYYY-MM -> count)
    monthly_totals: dict[str, int] = defaultdict(int)
    monthly_day_counts: dict[str, int] = defaultdict(int)
    for d in days:
        ym = d["date"][:7]
        monthly_totals[ym] += d["contributionCount"]
        monthly_day_counts[ym] += 1

    sorted_months = sorted(monthly_totals.keys())
    # Keep the latest 12 months; if 13 months exist (partial oldest + partial newest),
    # drop the partial oldest month so we always display 12 crisp chronological months.
    if len(sorted_months) > 12:
        sorted_months = sorted_months[-12:]

    months = []
    for ym in sorted_months:
        year, month = map(int, ym.split("-"))
        label = dt.date(year, month, 1).strftime("%b")
        months.append({
            "ym": ym,
            "label": label,
            "count": monthly_totals[ym],
        })

    # Merge public repo commits & PRs
    repo_map: dict[str, dict] = {}
    for entry in collection.get("commitContributionsByRepository", []):
        repo = entry["repository"]
        if repo.get("isPrivate"):
            continue
        name = repo["nameWithOwner"]
        lang = (repo.get("primaryLanguage") or {}).get("name") or "Other"
        item = repo_map.setdefault(name, {"name": name, "lang": lang, "commits": 0, "prs": 0})
        item["commits"] += entry["contributions"]["totalCount"]

    for entry in collection.get("pullRequestContributionsByRepository", []):
        repo = entry["repository"]
        if repo.get("isPrivate"):
            continue
        name = repo["nameWithOwner"]
        lang = (repo.get("primaryLanguage") or {}).get("name") or "Other"
        item = repo_map.setdefault(name, {"name": name, "lang": lang, "commits": 0, "prs": 0})
        item["prs"] += entry["contributions"]["totalCount"]

    top_repos = sorted(
        repo_map.values(),
        key=lambda r: (r["commits"] + r["prs"], r["prs"], r["commits"]),
        reverse=True,
    )[:MAX_TOP_REPOS]

    return {
        "total_contributions": total_contributions,
        "active_days": active_days,
        "commits": collection["totalCommitContributions"],
        "prs": collection["totalPullRequestContributions"],
        "reviews": collection["totalPullRequestReviewContributions"],
        "issues": collection["totalIssueContributions"],
        "months": months,
        "top_repos": top_repos,
    }


def smooth_curve_path(points: list[tuple[float, float]]) -> str:
    """Create a smooth monotonic-clamped cubic Bezier SVG path through points."""
    if not points:
        return ""
    if len(points) == 1:
        x, y = points[0]
        return f"M {x:.1f} {y:.1f}"

    n = len(points)
    # Compute finite-difference slopes with Fritsch-Carlson monotonicity clamp
    dx = [points[i + 1][0] - points[i][0] for i in range(n - 1)]
    dy = [points[i + 1][1] - points[i][1] for i in range(n - 1)]
    sec = [dy[i] / dx[i] if dx[i] else 0.0 for i in range(n - 1)]

    m = [0.0] * n
    m[0] = sec[0]
    m[-1] = sec[-1]
    for i in range(1, n - 1):
        if sec[i - 1] * sec[i] <= 0:
            m[i] = 0.0
        else:
            m[i] = (sec[i - 1] + sec[i]) / 2.0

    for i in range(n - 1):
        if sec[i] == 0:
            m[i] = 0.0
            m[i + 1] = 0.0
        else:
            a = m[i] / sec[i]
            b = m[i + 1] / sec[i]
            s = (a * a + b * b) ** 0.5
            if s > 3.0:
                t = 3.0 / s
                m[i] = t * a * sec[i]
                m[i + 1] = t * b * sec[i]

    cmds = [f"M {points[0][0]:.1f} {points[0][1]:.1f}"]
    for i in range(n - 1):
        x0, y0 = points[i]
        x1, y1 = points[i + 1]
        h = dx[i] / 3.0
        c1x, c1y = x0 + h, y0 + m[i] * h
        c2x, c2y = x1 - h, y1 - m[i + 1] * h
        cmds.append(f"C {c1x:.1f} {c1y:.1f}, {c2x:.1f} {c2y:.1f}, {x1:.1f} {y1:.1f}")
    return " ".join(cmds)


def nice_ceil(value: int) -> int:
    if value <= 10:
        return 10
    for step in (25, 50, 100, 200, 250, 500):
        if value <= step * 6:
            return ((value + step - 1) // step) * step
    return ((value + 99) // 100) * 100


def format_repo_label(name: str, username: str, max_len: int = 24) -> str:
    prefix = f"{username}/"
    display = name[len(prefix):] if name.lower().startswith(prefix.lower()) else name
    if len(display) <= max_len:
        return display
    return display[: max_len - 1] + "…"


def render_analytics_svg(stats: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    months = stats["months"]
    max_raw = max((m["count"] for m in months), default=1)
    y_max = nice_ceil(max_raw)
    peak_idx = max(range(len(months)), key=lambda i: months[i]["count"])
    peak_month = months[peak_idx]

    # Plot coordinates (left panel: x=54..488, y=98..172)
    plot_left = 54.0
    plot_right = 486.0
    plot_top = 100.0
    plot_bottom = 172.0
    plot_h = plot_bottom - plot_top

    n_pts = len(months)
    step_x = (plot_right - plot_left) / max(n_pts - 1, 1)
    points = []
    for i, m in enumerate(months):
        x = plot_left + i * step_x
        y = plot_bottom - (m["count"] / y_max) * plot_h
        points.append((x, y))

    line_d = smooth_curve_path(points)
    area_d = f"{line_d} L {points[-1][0]:.1f} {plot_bottom:.1f} L {points[0][0]:.1f} {plot_bottom:.1f} Z"

    # Month labels and dots
    month_svg_parts = []
    for i, (m, (x, y)) in enumerate(zip(months, points)):
        is_peak = i == peak_idx
        label_fill = t["ink"] if is_peak else t["muted"]
        label_weight = "600" if is_peak else "500"
        month_svg_parts.append(
            f'    <text x="{x:.1f}" y="189" text-anchor="middle" class="sans" font-size="10" font-weight="{label_weight}" fill="{label_fill}">{html.escape(m["label"])}</text>'
        )
        if is_peak:
            month_svg_parts.append(
                f'    <circle cx="{x:.1f}" cy="{y:.1f}" r="7.5" fill="{t["peak_ring"]}" fill-opacity="0.18" />'
            )
            month_svg_parts.append(
                f'    <circle cx="{x:.1f}" cy="{y:.1f}" r="3.6" fill="{t["point_fill"]}" stroke="{t["peak_ring"]}" stroke-width="2" />'
            )
        else:
            month_svg_parts.append(
                f'    <circle cx="{x:.1f}" cy="{y:.1f}" r="2.4" fill="{t["point_fill"]}" stroke="{t["curve_mid"]}" stroke-width="1.5" />'
            )

    # Public activity mix segmented bar (x=24, width=464)
    mix_items = [
        ("Commits", stats["commits"], t["mix_commits"]),
        ("PRs", stats["prs"], t["mix_prs"]),
        ("Reviews", stats["reviews"], t["mix_reviews"]),
        ("Issues", stats["issues"], t["mix_issues"]),
    ]
    mix_total = sum(v for _, v, _ in mix_items) or 1
    bar_x = 24.0
    bar_w = 464.0
    gap = 2.0
    non_zero = sum(1 for _, v, _ in mix_items if v > 0)
    usable_w = bar_w - gap * max(non_zero - 1, 0)

    seg_rects = []
    cur_x = bar_x
    for _, val, color in mix_items:
        if val <= 0:
            continue
        w = max((val / mix_total) * usable_w, 4.0)
        seg_rects.append(
            f'      <rect x="{cur_x:.1f}" y="227" width="{w:.1f}" height="7" fill="{color}" />'
        )
        cur_x += w + gap

    legend_positions = [24, 144, 242, 362]
    legend_parts = []
    for (label, val, color), lx in zip(mix_items, legend_positions):
        legend_parts.append(
            f'    <circle cx="{lx + 4}" cy="249.5" r="3.2" fill="{color}" />\n'
            f'    <text x="{lx + 13}" y="253" class="sans" font-size="11.5" fill="{t["muted"]}">{label} '
            f'<tspan font-weight="600" fill="{t["ink"]}">{val:,}</tspan></text>'
        )

    # Top contributed repositories (right column: x=532..816, width=284)
    repos = stats["top_repos"]
    max_repo_score = max((r["commits"] + r["prs"] for r in repos), default=1)
    repo_parts = []
    for idx, repo in enumerate(repos):
        ry = 98 + idx * 33
        score = repo["commits"] + repo["prs"]
        lang_color = t["lang_colors"].get(repo["lang"], t["default_lang"])
        fill_w = max((score / max_repo_score) * 284.0, 8.0)
        short_name = html.escape(format_repo_label(repo["name"], USERNAME))

        if repo["prs"] > 0 and repo["commits"] > 0:
            metric = f'{repo["commits"]}c · {repo["prs"]}pr'
        elif repo["commits"] > 0:
            metric = f'{repo["commits"]}c'
        else:
            metric = f'{repo["prs"]}pr'

        repo_parts.append(
            f'    <g transform="translate(532, {ry})">\n'
            f'      <circle cx="4" cy="6" r="3.2" fill="{lang_color}" />\n'
            f'      <text x="14" y="10" class="sans" font-size="11.8" font-weight="500" fill="{t["body"]}">{short_name}</text>\n'
            f'      <text x="284" y="10" text-anchor="end" class="mono" font-size="10.5" fill="{t["muted"]}">{html.escape(metric)}</text>\n'
            f'      <rect x="0" y="17" width="284" height="4.5" rx="2.25" fill="{t["track"]}" />\n'
            f'      <rect x="0" y="17" width="{fill_w:.1f}" height="4.5" rx="2.25" fill="url(#repoBar)" />\n'
            f'    </g>'
        )

    total_str = f'{stats["total_contributions"]:,}'
    active_str = f'{stats["active_days"]}'
    peak_str = f'Peak: {peak_month["count"]:,} ({peak_month["label"]})'
    y_mid = y_max // 2

    # Compute KPI chip widths neatly so they stay crisp & right-aligned at x=816
    chip2_text = f"{active_str} active days"
    chip2_w = 24 + len(chip2_text) * 5.7 + 10
    chip2_x = 816 - chip2_w

    chip1_text = f"{total_str} contributions"
    chip1_w = 24 + len(chip1_text) * 5.7 + 10
    chip1_x = chip2_x - 8 - chip1_w

    return f"""<svg width="840" height="278" viewBox="0 0 840 278" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="title desc">
  <title id="title">Contribution Analytics — {html.escape(USERNAME)}</title>
  <desc id="desc">Past 12 months GitHub contribution curve ({total_str} total contributions across {active_str} active days), public activity breakdown, and top contributed repositories.</desc>

  <defs>
    <linearGradient id="curveGrad" x1="54" y1="0" x2="486" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{t["curve_start"]}" />
      <stop offset="55%" stop-color="{t["curve_mid"]}" />
      <stop offset="100%" stop-color="{t["curve_end"]}" />
    </linearGradient>

    <linearGradient id="areaGrad" x1="0" y1="100" x2="0" y2="172" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{t["area_top"]}" stop-opacity="{t["area_top_op"]}" />
      <stop offset="100%" stop-color="{t["area_bot"]}" stop-opacity="{t["area_bot_op"]}" />
    </linearGradient>

    <linearGradient id="repoBar" x1="0" y1="0" x2="284" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{t["bar_start"]}" />
      <stop offset="100%" stop-color="{t["bar_end"]}" />
    </linearGradient>

    <clipPath id="mixBarClip">
      <rect x="24" y="227" width="464" height="7" rx="3.5" />
    </clipPath>
  </defs>

  <style>
    .sans {{
      font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, Ubuntu, "Helvetica Neue", sans-serif;
    }}
    .mono {{
      font-family: "JetBrains Mono", "SF Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    }}
  </style>

  <!-- Outer card frame -->
  <rect x="0.5" y="0.5" width="839" height="277" rx="14" fill="{t["bg"]}" stroke="{t["border"]}" stroke-width="1" />

  <!-- Header bar -->
  <text x="24" y="37" class="sans" font-size="17.5" font-weight="600" fill="{t["title"]}">Contribution Analytics<tspan dx="10" font-size="12" font-weight="400" fill="{t["muted"]}">· Past 12 Months</tspan></text>

  <!-- KPI Chips -->
  <g>
    <rect x="{chip1_x:.1f}" y="20" width="{chip1_w:.1f}" height="24" rx="12" fill="{t["chip_bg"]}" stroke="{t["chip_border"]}" stroke-width="1" />
    <circle cx="{chip1_x + 12:.1f}" cy="32" r="3" fill="{t["title"]}" />
    <text x="{chip1_x + 21:.1f}" y="35.8" class="sans" font-size="11.5" fill="{t["muted"]}"><tspan font-weight="600" fill="{t["ink"]}">{total_str}</tspan> contributions</text>

    <rect x="{chip2_x:.1f}" y="20" width="{chip2_w:.1f}" height="24" rx="12" fill="{t["chip_bg"]}" stroke="{t["chip_border"]}" stroke-width="1" />
    <circle cx="{chip2_x + 12:.1f}" cy="32" r="3" fill="{t["peak_ring"]}" />
    <text x="{chip2_x + 21:.1f}" y="35.8" class="sans" font-size="11.5" fill="{t["muted"]}"><tspan font-weight="600" fill="{t["ink"]}">{active_str}</tspan> active days</text>
  </g>

  <!-- Header separator -->
  <rect x="24" y="57" width="792" height="1" fill="{t["divider"]}" />

  <!-- Left panel: Monthly contribution area chart -->
  <g>
    <text x="24" y="80" class="sans" font-size="10.2" font-weight="600" fill="{t["muted"]}" letter-spacing="0.9">MONTHLY CADENCE</text>
    <text x="488" y="80" text-anchor="end" class="mono" font-size="10.5" fill="{t["muted"]}">{html.escape(peak_str)}</text>

    <!-- Horizontal gridlines & Y-axis ticks -->
    <line x1="54" y1="100" x2="486" y2="100" stroke="{t["grid"]}" stroke-width="1" stroke-dasharray="3 4" />
    <line x1="54" y1="136" x2="486" y2="136" stroke="{t["grid"]}" stroke-width="1" stroke-dasharray="3 4" />
    <line x1="54" y1="172" x2="486" y2="172" stroke="{t["divider"]}" stroke-width="1" />

    <text x="46" y="103.5" text-anchor="end" class="mono" font-size="9.5" fill="{t["muted"]}">{y_max}</text>
    <text x="46" y="139.5" text-anchor="end" class="mono" font-size="9.5" fill="{t["muted"]}">{y_mid}</text>
    <text x="46" y="175" text-anchor="end" class="mono" font-size="9.5" fill="{t["muted"]}">0</text>

    <!-- Area & Smooth Curve -->
    <path d="{area_d}" fill="url(#areaGrad)" />
    <path d="{line_d}" stroke="url(#curveGrad)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" fill="none" />

    <!-- Points & Month Labels -->
{chr(10).join(month_svg_parts)}
  </g>

  <!-- Left bottom: Public activity breakdown -->
  <g>
    <text x="24" y="216" class="sans" font-size="10.2" font-weight="600" fill="{t["muted"]}" letter-spacing="0.9">PUBLIC ACTIVITY MIX</text>
    <text x="488" y="216" text-anchor="end" class="mono" font-size="10.5" fill="{t["muted"]}">{mix_total:,} events</text>

    <rect x="24" y="227" width="464" height="7" rx="3.5" fill="{t["track"]}" />
    <g clip-path="url(#mixBarClip)">
{chr(10).join(seg_rects)}
    </g>

{chr(10).join(legend_parts)}
  </g>

  <!-- Vertical column separator -->
  <rect x="510" y="72" width="1" height="186" fill="{t["divider"]}" />

  <!-- Right panel: Top active repositories -->
  <g>
    <text x="532" y="80" class="sans" font-size="10.2" font-weight="600" fill="{t["muted"]}" letter-spacing="0.9">TOP ACTIVE REPOS</text>
    <text x="816" y="80" text-anchor="end" class="mono" font-size="10" fill="{t["muted"]}">COMMITS · PRS</text>

{chr(10).join(repo_parts)}
  </g>
</svg>
"""


def fetch_blog_posts(rss_url: str, limit: int = MAX_BLOG_POSTS) -> list[dict]:
    req = urllib.request.Request(
        rss_url,
        headers={"User-Agent": f"{USERNAME}-profile-generator"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        xml_bytes = resp.read()

    root = ET.fromstring(xml_bytes)
    posts = []
    for item in root.findall("./channel/item")[:limit]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub_raw = (item.findtext("pubDate") or "").strip()
        date_str = ""
        if pub_raw:
            try:
                parsed = email.utils.parsedate_to_datetime(pub_raw)
                date_str = parsed.strftime("%Y-%m-%d")
            except (TypeError, ValueError):
                date_str = pub_raw[:10]
        if title and link:
            posts.append({"title": title, "link": link, "date": date_str})
    return posts


def update_readme_blog_posts(readme_path: Path, posts: list[dict]) -> bool:
    if not posts or not readme_path.exists():
        return False

    content = readme_path.read_text(encoding="utf-8")
    start_marker = "<!-- BLOG-POSTS:START -->"
    end_marker = "<!-- BLOG-POSTS:END -->"
    if start_marker not in content or end_marker not in content:
        return False

    lines = [
        f"- `{p['date']}` · [{p['title']}]({p['link']})" if p["date"] else f"- [{p['title']}]({p['link']})"
        for p in posts
    ]
    replacement = f"{start_marker}\n" + "\n".join(lines) + f"\n{end_marker}"
    updated = re.sub(
        rf"{re.escape(start_marker)}.*?{re.escape(end_marker)}",
        replacement,
        content,
        flags=re.DOTALL,
    )
    if updated != content:
        readme_path.write_text(updated, encoding="utf-8")
        return True
    return False


def main() -> int:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Fetching GitHub GraphQL contributions for {USERNAME}...")
    collection = fetch_github_data(USERNAME)
    stats = prepare_analytics(collection)

    for theme_name in ("dark", "light"):
        svg = render_analytics_svg(stats, theme_name)
        out_path = ASSETS_DIR / f"analytics-{theme_name}.svg"
        out_path.write_text(svg, encoding="utf-8")
        print(f"Wrote {out_path.relative_to(ROOT)}")

    try:
        print(f"Fetching blog RSS from {BLOG_RSS_URL}...")
        posts = fetch_blog_posts(BLOG_RSS_URL, MAX_BLOG_POSTS)
        if update_readme_blog_posts(README_PATH, posts):
            print(f"Updated {len(posts)} blog posts in README.md")
        else:
            print(f"Fetched {len(posts)} blog posts (README.md unchanged or markers not yet present)")
    except (urllib.error.URLError, ET.ParseError, TimeoutError) as exc:
        print(f"Warning: skipped blog RSS sync ({exc})", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
