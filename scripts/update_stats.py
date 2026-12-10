#!/usr/bin/env python3
"""Fetch GitHub GraphQL stats for jubayerprantor and render dual-theme stats SVGs."""

from datetime import datetime, timezone
import html
import json
import os
import sys
import urllib.request

USERNAME = os.environ.get("GITHUB_USERNAME", "jubayerprantor")
ASSETS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "assets",
)

GRAPHQL_URL = "https://api.github.com/graphql"

THEMES = {
    "dark": {
        "surface": "#161b22",
        "border": "#30363d",
        "divider": "#21262d",
        "text_primary": "#ffffff",
        "text_secondary": "#c9d1d9",
        "text_muted": "#8b949e",
        "track": "#21262d",
        "accent": "#ef4444",
        "lang_palette": ["#ef4444", "#f87171", "#f59e0b", "#4b5563"],
        "heatmap": ["#21262d", "#5c1d22", "#991b1b", "#ef4444"],
    },
    "light": {
        "surface": "#f6f8fa",
        "border": "#d0d7de",
        "divider": "#e5e7eb",
        "text_primary": "#1f2328",
        "text_secondary": "#424a53",
        "text_muted": "#656d76",
        "track": "#eaeef2",
        "accent": "#dc2626",
        "lang_palette": ["#dc2626", "#ef4444", "#d97706", "#9ca3af"],
        "heatmap": ["#ebedf0", "#fca5a5", "#ef4444", "#b91c1c"],
    },
}

STATS_QUERY = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    contributionsCollection {
      totalCommitContributions
      restrictedContributionsCount
      contributionCalendar {
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
    pullRequests(states: MERGED) {
      totalCount
    }
    repositoriesContributedTo(
      first: 1
      includeUserRepositories: true
      contributionTypes: [COMMIT, PULL_REQUEST, ISSUE, REPOSITORY]
    ) {
      totalCount
    }
    repositories(
      ownerAffiliations: OWNER
      isFork: false
      first: 100
      after: $cursor
    ) {
      pageInfo {
        hasNextPage
        endCursor
      }
      nodes {
        stargazerCount
        languages(first: 10, orderBy: { field: SIZE, direction: DESC }) {
          edges {
            size
            node {
              name
            }
          }
        }
      }
    }
  }
}
"""


def graphql_request(token: str, variables: dict) -> dict:
    """Execute a GitHub GraphQL API request using urllib."""
    payload = json.dumps({"query": STATS_QUERY, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "jubayerprantor-profile-stats",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "errors" in data:
        raise RuntimeError(f"GraphQL errors: {data['errors']}")
    return data["data"]


def compute_current_streak(days: list[dict]) -> int:
    """Compute current contribution streak in days from chronological calendar days."""
    if not days:
        return 0
    sorted_days = sorted(days, key=lambda d: d["date"])
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    past_and_today = [d for d in sorted_days if d["date"] <= today_str]
    if not past_and_today:
        return 0

    idx = len(past_and_today) - 1
    if past_and_today[idx]["date"] == today_str and past_and_today[idx]["contributionCount"] == 0:
        idx -= 1

    streak = 0
    while idx >= 0 and past_and_today[idx]["contributionCount"] > 0:
        streak += 1
        idx -= 1
    return streak


def fetch_github_stats(token: str) -> dict:
    """Fetch and aggregate all profile metrics from GitHub GraphQL API."""
    cursor = None
    total_stars = 0
    lang_sizes: dict[str, int] = {}
    summary = None

    while True:
        data = graphql_request(token, {"login": USERNAME, "cursor": cursor})
        user = data["user"]
        if summary is None:
            summary = user

        repos = user["repositories"]
        for node in repos["nodes"]:
            total_stars += node["stargazerCount"]
            for edge in node["languages"]["edges"]:
                name = edge["node"]["name"]
                lang_sizes[name] = lang_sizes.get(name, 0) + edge["size"]

        if not repos["pageInfo"]["hasNextPage"]:
            break
        cursor = repos["pageInfo"]["endCursor"]

    contrib = summary["contributionsCollection"]
    commits_year = (
        contrib["totalCommitContributions"] + contrib["restrictedContributionsCount"]
    )
    prs_merged = summary["pullRequests"]["totalCount"]
    contributed_repos = summary["repositoriesContributedTo"]["totalCount"]

    all_days = [
        day
        for week in contrib["contributionCalendar"]["weeks"]
        for day in week["contributionDays"]
    ]
    current_streak = compute_current_streak(all_days)

    sorted_days = sorted(all_days, key=lambda d: d["date"])
    last_42 = sorted_days[-42:]
    while len(last_42) < 42:
        last_42.insert(0, {"date": "", "contributionCount": 0})

    sorted_langs = sorted(lang_sizes.items(), key=lambda kv: kv[1], reverse=True)
    total_bytes = sum(size for _, size in sorted_langs) or 1
    top3 = sorted_langs[:3]
    other_bytes = sum(size for _, size in sorted_langs[3:])

    languages = [
        {"name": name, "pct": round((size / total_bytes) * 100, 1)}
        for name, size in top3
    ]
    if other_bytes > 0:
        other_pct = round(max(0.0, 100.0 - sum(item["pct"] for item in languages)), 1)
        languages.append({"name": "Other", "pct": other_pct})

    return {
        "commits_year": commits_year,
        "prs_merged": prs_merged,
        "total_stars": total_stars,
        "current_streak": current_streak,
        "contributed_repos": contributed_repos,
        "languages": languages,
        "heatmap_counts": [d["contributionCount"] for d in last_42],
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }


def heatmap_color(count: int, max_count: int, scale: list[str]) -> str:
    """Map contribution count to 4-step intensity scale."""
    if count <= 0:
        return scale[0]
    if max_count <= 1:
        return scale[3]
    ratio = count / max_count
    if ratio <= 0.33:
        return scale[1]
    if ratio <= 0.66:
        return scale[2]
    return scale[3]


def render_svg(stats: dict, theme_name: str) -> str:
    """Render the 1080x260 stats dashboard SVG for a given theme."""
    t = THEMES[theme_name]
    palette = t["lang_palette"]
    langs = stats["languages"] or [{"name": "Python", "pct": 100.0}]

    bar_x = 572
    bar_y = 78
    bar_w = 476
    bar_h = 12
    bar_segments = []
    cursor_x = float(bar_x)
    total_pct = sum(item["pct"] for item in langs) or 100.0
    for idx, item in enumerate(langs):
        seg_w = (item["pct"] / total_pct) * bar_w
        if idx == len(langs) - 1:
            seg_w = (bar_x + bar_w) - cursor_x
        color = palette[idx % len(palette)]
        bar_segments.append(
            f'<rect x="{cursor_x:.2f}" y="{bar_y}" width="{max(seg_w, 0):.2f}" '
            f'height="{bar_h}" fill="{color}" />'
        )
        cursor_x += seg_w

    legend_items = []
    leg_x = 572
    leg_y = 112
    for idx, item in enumerate(langs):
        color = palette[idx % len(palette)]
        label = html.escape(f"{item['name']} {item['pct']:.1f}%")
        offset_x = leg_x + idx * 119
        legend_items.append(
            f'<circle cx="{offset_x + 4}" cy="{leg_y - 4}" r="4" fill="{color}" />'
            f'<text x="{offset_x + 13}" y="{leg_y}" font-size="11.5" fill="{t["text_secondary"]}">{label}</text>'
        )

    counts = stats["heatmap_counts"]
    max_count = max(counts) if counts else 1
    grid_x = 572
    grid_y = 176
    cell = 18
    gap = 4.9
    cells = []
    for i, count in enumerate(counts[:42]):
        col = i // 2
        row = i % 2
        cx = grid_x + col * (cell + gap)
        cy = grid_y + row * (cell + gap)
        fill = heatmap_color(count, max_count, t["heatmap"])
        cells.append(
            f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{cell}" height="{cell}" rx="4" '
            f'fill="{fill}" stroke="{t["border"]}" stroke-width="0.6" />'
        )

    metrics = [
        ("Commits (Year)", f"{stats['commits_year']:,}", t["text_primary"]),
        ("PRs Merged", f"{stats['prs_merged']:,}", t["text_primary"]),
        ("Total Stars", f"{stats['total_stars']:,}", t["text_primary"]),
        ("Current Streak", f"{stats['current_streak']}d", t["accent"]),
        ("Contributed Repos", f"{stats['contributed_repos']:,}", t["text_primary"]),
    ]
    metric_rows = []
    for idx, (label, val, val_color) in enumerate(metrics):
        ry = 76 + idx * 36
        metric_rows.append(
            f'<text x="32" y="{ry}" font-size="13.5" fill="{t["text_muted"]}">{html.escape(label)}</text>'
            f'<text x="508" y="{ry}" text-anchor="end" font-size="15" font-weight="700" '
            f'font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" '
            f'fill="{val_color}">{html.escape(val)}</text>'
        )
        if idx < len(metrics) - 1:
            metric_rows.append(
                f'<line x1="32" y1="{ry + 12}" x2="508" y2="{ry + 12}" stroke="{t["divider"]}" stroke-width="1" />'
            )

    updated = html.escape(stats["updated_at"])

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 260" width="100%" fill="none">
  <defs>
    <clipPath id="langBarClip">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="6" />
    </clipPath>
  </defs>

  <rect x="0.75" y="0.75" width="1078.5" height="258.5" rx="12" fill="{t['surface']}" stroke="{t['border']}" stroke-width="1.5" />

  <line x1="540" y1="24" x2="540" y2="236" stroke="{t['divider']}" stroke-width="1.5" />

  <g font-family="system-ui, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif">
    <text x="32" y="38" font-size="12" font-weight="700" letter-spacing="1.2" fill="{t['text_muted']}">ACTIVITY METRICS</text>
    <circle cx="174" cy="34" r="3" fill="{t['accent']}" />
    {''.join(metric_rows)}
  </g>

  <g font-family="system-ui, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif">
    <text x="572" y="38" font-size="12" font-weight="700" letter-spacing="1.2" fill="{t['text_muted']}">LANGUAGE BREAKDOWN</text>
    <text x="1048" y="38" text-anchor="end" font-size="11" fill="{t['text_muted']}" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace">Updated {updated}</text>

    <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="6" fill="{t['track']}" />
    <g clip-path="url(#langBarClip)">
      {''.join(bar_segments)}
    </g>
    {''.join(legend_items)}
  </g>

  <g font-family="system-ui, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif">
    <text x="572" y="154" font-size="12" font-weight="700" letter-spacing="1.2" fill="{t['text_muted']}">CONTRIBUTION TREND (LAST 42 DAYS)</text>
    <g>
      {''.join(cells)}
    </g>
  </g>
</svg>
"""


def fallback_stats() -> dict:
    """Provide initial placeholder stats when running locally without GITHUB_TOKEN."""
    return {
        "commits_year": 0,
        "prs_merged": 0,
        "total_stars": 0,
        "current_streak": 0,
        "contributed_repos": 0,
        "languages": [
            {"name": "Python", "pct": 45.0},
            {"name": "C++", "pct": 30.0},
            {"name": "C#", "pct": 15.0},
            {"name": "Other", "pct": 10.0},
        ],
        "heatmap_counts": [0] * 42,
        "updated_at": "Pending CI sync",
    }


def main() -> int:
    allow_fallback = "--allow-fallback" in sys.argv
    token = os.environ.get("GITHUB_TOKEN", "").strip()

    if token:
        stats = fetch_github_stats(token)
    elif allow_fallback:
        stats = fallback_stats()
    else:
        print("Error: GITHUB_TOKEN environment variable is required.", file=sys.stderr)
        return 1

    os.makedirs(ASSETS_DIR, exist_ok=True)
    for theme_name in ("dark", "light"):
        out_path = os.path.join(ASSETS_DIR, f"stats-{theme_name}.svg")
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(render_svg(stats, theme_name))
        print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
