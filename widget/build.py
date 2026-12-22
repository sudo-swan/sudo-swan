"""깃허브 통계를 읽어 프로필 위젯 SVG 네 장을 만든다.

사용법
  GITHUB_TOKEN=... python widget/build.py dist            깃허브에서 숫자를 읽어 만든다
  python widget/build.py dist --data widget/sample.json   저장해 둔 숫자로 만든다
"""
import base64
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

USER = "sudo-swan"
NAME = "Sangwoo An"
SKIP_REPOS = {USER}  # 이 저장소의 코드는 언어 통계에서 뺀다
KST = timezone(timedelta(hours=9))
HERE = Path(__file__).parent

QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!, $after: String) {
  user(login: $login) {
    followers { totalCount }
    pullRequests { totalCount }
    issues { totalCount }
    year: contributionsCollection {
      totalCommitContributions
      totalPullRequestReviewContributions
    }
    months: contributionsCollection(from: $from, to: $to) {
      contributionCalendar { weeks { contributionDays { date contributionCount } } }
    }
    repositories(first: 100, after: $after, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      pageInfo { hasNextPage endCursor }
      nodes {
        name
        stargazerCount
        languages(first: 50) { edges { size node { name color } } }
      }
    }
  }
}
"""


# 숫자 읽기

def ask(variables):
    request = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": QUERY, "variables": variables}).encode(),
        headers={
            "Authorization": "bearer " + os.environ["GITHUB_TOKEN"],
            "Content-Type": "application/json",
            "User-Agent": USER,
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        body = json.load(response)
    if body.get("errors") or not (body.get("data") or {}).get("user"):
        raise SystemExit(f"깃허브 응답 오류: {body.get('errors')}")
    return body["data"]["user"]


def last_twelve_months(now):
    """이번 달을 포함한 최근 열두 달을 (연, 월)로 돌려준다."""
    last = now.year * 12 + now.month - 1
    return [divmod(n, 12) for n in range(last - 11, last + 1)]


def fetch():
    now = datetime.now(KST)
    keys = [f"{y}-{m + 1:02d}" for y, m in last_twelve_months(now)]
    variables = {
        "login": USER,
        "from": keys[0] + "-01T00:00:00Z",
        "to": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "after": None,
    }
    user = ask(variables)
    repos = list(user["repositories"]["nodes"])
    page = user["repositories"]["pageInfo"]
    while page["hasNextPage"]:
        more = ask({**variables, "after": page["endCursor"]})["repositories"]
        repos += more["nodes"]
        page = more["pageInfo"]

    months = dict.fromkeys(keys, 0)
    for week in user["months"]["contributionCalendar"]["weeks"]:
        for day in week["contributionDays"]:
            if day["date"][:7] in months:
                months[day["date"][:7]] += day["contributionCount"]

    languages = {}
    for repo in repos:
        if repo["name"] in SKIP_REPOS:
            continue
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            entry = languages.setdefault(name, [0, edge["node"]["color"] or "#8e8e93"])
            entry[0] += edge["size"]

    return {
        "commits": user["year"]["totalCommitContributions"],
        "reviews": user["year"]["totalPullRequestReviewContributions"],
        "pull_requests": user["pullRequests"]["totalCount"],
        "issues": user["issues"]["totalCount"],
        "followers": user["followers"]["totalCount"],
        "stars": sum(repo["stargazerCount"] for repo in repos),
        "months": months,
        "languages": languages,
    }


# 계산

def rank(data):
    """github-readme-stats(MIT)와 같은 식. (등급, 상위 몇 %)를 돌려준다."""
    def grow(x):
        return 1 - 2 ** -x

    def settle(x):
        return x / (1 + x)

    score = (
        2 * grow(data["commits"] / 250)
        + 3 * grow(data["pull_requests"] / 50)
        + 1 * grow(data["issues"] / 25)
        + 1 * grow(data["reviews"] / 2)
        + 4 * settle(data["stars"] / 50)
        + 1 * settle(data["followers"] / 10)
    ) / 12
    top = (1 - score) * 100
    limits = [1, 12.5, 25, 37.5, 50, 62.5, 75, 87.5, 100]
    names = ["S", "A+", "A", "A-", "B+", "B", "B-", "C+", "C"]
    return next(name for name, limit in zip(names, limits) if top <= limit), top


def language_share(languages):
    """많이 쓴 다섯 개와 나머지. 합이 정확히 100.0이 되게 맞춘다."""
    ordered = sorted(languages.items(), key=lambda item: -item[1][0])
    rows = [(name, size, color) for name, (size, color) in ordered[:5]]
    rest = sum(size for _, (size, _) in ordered[5:])
    if rest:
        rows.append(("Other", rest, "#8e8e93"))
    total = sum(size for _, size, _ in rows) or 1
    exact = [size * 1000 / total for _, size, _ in rows]
    tenths = [int(value) for value in exact]
    order = sorted(range(len(rows)), key=lambda i: tenths[i] - exact[i])
    for i in order[: 1000 - sum(tenths) if rows else 0]:
        tenths[i] += 1
    return [(name, value / 10, color) for (name, _, color), value in zip(rows, tenths)]


# 그리기

THEMES = {
    "light": dict(ink="#231821", sub="#52404b", title="#2a1a22", accent="#c8501f",
                  track="rgba(60,34,44,.16)", empty="rgba(60,34,44,.18)", ring="rgba(255,255,255,.75)"),
    "dark": dict(ink="#ffffff", sub="#ddd3e2", title="#ffffff", accent="#ff9d63",
                 track="rgba(255,255,255,.20)", empty="rgba(255,255,255,.20)", ring="rgba(255,255,255,.28)"),
}

LAYOUTS = {
    "desktop": dict(
        size=(880, 460), title=(32, 56.4, 37), handle=(33, 88.1, 18),
        rank=(448, 28, 194, 194, 56, 36), commits=(658, 28, 194, 194),
        months=(28, 238, 404, 194, 88), languages=(448, 238, 404, 194, 24),
    ),
    "phone": dict(
        size=(390, 850), title=(24, 57.5, 34), handle=(25, 87.5, 17),
        rank=(16, 245, 172, 171, 50, 33), commits=(202, 245, 172, 171),
        months=(16, 430, 358, 190, 84), languages=(16, 634, 358, 200, 18),
    ),
}


def num(value):
    return f"{value:.2f}".rstrip("0").rstrip(".")


def text(x, y, value, size, weight, fill, spacing=-0.32, anchor="start"):
    # 오른쪽과 가운데 정렬은 마지막 글자 뒤에 붙는 자간만큼 어긋나서 되돌린다
    if anchor == "end":
        x += spacing
    elif anchor == "middle":
        x += spacing / 2
    return (f'<text x="{num(x)}" y="{num(y)}" font-size="{num(size)}" font-weight="{weight}" fill="{fill}" '
            f'letter-spacing="{num(spacing)}" text-anchor="{anchor}">{escape(value)}</text>')


def rect(x, y, w, h, r, fill):
    return f'<rect x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{num(h)}" rx="{num(min(r, w / 2, h / 2))}" fill="{fill}"/>'


def draw_rank(box, data, t):
    x, y, w, h, radius, size = box
    name, top = rank(data)
    cx, cy = x + w / 2, y + h - 18 - radius
    r, stroke = radius * 48 / 56, radius * 11 / 56
    around = 2 * 3.14159265 * r
    ring = f'cx="{num(cx)}" cy="{num(cy)}" r="{num(r)}" fill="none" stroke-width="{num(stroke)}"'
    return [
        text(x + 18, y + 31.6, "GitHub Rank", 14, 600, t["ink"]),
        f'<circle {ring} stroke="{t["track"]}"/>',
        f'<circle {ring} stroke="{t["accent"]}" stroke-linecap="round" '
        f'stroke-dasharray="{num(max(1, around * (100 - top) / 100))} {num(around)}" transform="rotate(-90 {num(cx)} {num(cy)})"/>',
        text(cx, cy + size * 0.363, name, size, 700, t["ink"], -0.04 * size, "middle"),
    ]


def draw_commits(box, data, t):
    x, y, w, h = box
    bottom = y + h - 18
    commits = f'{data["commits"]:,}'
    size = 46 if len(commits) <= 5 else 38
    pulls = f'{data["pull_requests"]:,}'
    return [
        text(x + 18, y + 31.6, "Commits", 14, 600, t["ink"]),
        text(x + 18, y + 77.9, commits, size, 700, t["ink"], -0.045 * size),
        text(x + 18, y + 99.9, "Past year", 13, 400, t["sub"]),
        rect(x + 18, bottom - 37.1, w - 36, 1, 0, t["track"]),
        text(x + 18, bottom - 3.4, "Pull requests", 14, 600, t["ink"]),
        text(x + w - 18, bottom - 3.4, pulls, 24 if len(pulls) <= 3 else 19, 700, t["ink"], anchor="end"),
    ]


def draw_months(box, data, t):
    x, y, w, h, tallest = box
    months = list(data["months"].items())
    years = {key[:4] for key, _ in months}
    heading = f"Contributions in {years.pop()}" if len(years) == 1 else "Contributions, past 12 months"
    out = [
        text(x + 20, y + 38.7, heading, 14, 600, t["ink"]),
        text(x + w - 20, y + 38.7, f"{sum(count for _, count in months):,}", 24, 700, t["ink"], anchor="end"),
    ]
    width, base = (w - 40 - 11 * 8) / 12, y + h - 36
    most = max(count for _, count in months) or 1
    for i, (key, count) in enumerate(months):
        left = x + 20 + i * (width + 8)
        height = max(6, round(count / most * tallest)) if count else 4
        out.append(rect(left, base - height, width, height, 6, t["accent"] if count else t["empty"]))
        out.append(text(left + width / 2, y + h - 19.6, "JFMAMJJASOND"[int(key[5:]) - 1], 12, 500, t["sub"], anchor="middle"))
    return out


def draw_languages(box, data, t):
    x, y, w, h, gap = box
    rows = language_share(data["languages"])
    out = [text(x + 20, y + 31.6, "Top Languages", 14, 600, t["ink"])]
    top = y + h - 18 - 70.4
    left, inner = x + 20, w - 40
    usable = inner - 3 * (len(rows) - 1)
    bar = (y + 35 + top - 16) / 2
    for _, share, color in rows:
        out.append(rect(left, bar, usable * share / 100, 16, 5, color))
        left += usable * share / 100 + 3
    column = (inner - gap) / 2
    for i, (name, share, color) in enumerate(rows):
        cx, cy = x + 20 + (i % 2) * (column + gap), top + (i // 2) * 26.8
        name = name if len(name) <= 11 else name[:10] + "…"
        out += [
            f'<circle cx="{num(cx + 5)}" cy="{num(cy + 8.4)}" r="5.75" fill="{color}" stroke="{t["ring"]}" stroke-width="1.5"/>',
            text(cx + 18, cy + 13.5, name, 14, 500, t["ink"]),
            text(cx + column, cy + 13.5, f"{share:.1f}%", 14, 600, t["ink"], anchor="end"),
        ]
    return out


def describe(data):
    shares = ", ".join(f"{name} {share:.1f}%" for name, share, _ in language_share(data["languages"]))
    return (f"{NAME} ({USER}) on GitHub. Rank {rank(data)[0]}. {data['commits']:,} commits in the past year. "
            f"{data['pull_requests']:,} pull requests. {sum(data['months'].values()):,} contributions in 12 months. {shares}.")


def draw(layout_name, theme_name, data):
    layout, t = LAYOUTS[layout_name], THEMES[theme_name]
    w, h = layout["size"]
    photo = base64.b64encode((HERE / "bg" / f"{layout_name}-{theme_name}.jpg").read_bytes()).decode()
    font = base64.b64encode((HERE / "font" / "Inter.woff2").read_bytes()).decode()
    x, y, size = layout["title"]
    parts = [text(x, y, NAME, size, 700, t["title"], -0.04 * size)]
    x, y, size = layout["handle"]
    parts.append(text(x, y, USER, size, 500, t["title"], -0.01 * size))
    parts += draw_rank(layout["rank"], data, t)
    parts += draw_commits(layout["commits"], data, t)
    parts += draw_months(layout["months"], data, t)
    parts += draw_languages(layout["languages"], data, t)
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-labelledby="d">',
        f'<title id="d">{escape(describe(data))}</title>',
        "<style>@font-face{font-family:Inter;font-weight:100 900;src:url(data:font/woff2;base64," + font + ") format('woff2')}"
        "text{font-family:-apple-system,BlinkMacSystemFont,'SF Pro Display',Inter,sans-serif}</style>",
        f'<clipPath id="c"><rect width="{w}" height="{h}" rx="32"/></clipPath>',
        f'<image width="{w}" height="{h}" clip-path="url(#c)" href="data:image/jpeg;base64,{photo}"/>',
        *parts,
        "</svg>",
    ]) + "\n"


def main():
    out = Path(sys.argv[1])
    if "--data" in sys.argv:
        data = json.loads(Path(sys.argv[sys.argv.index("--data") + 1]).read_text(encoding="utf-8"))
    else:
        data = fetch()
    out.mkdir(parents=True, exist_ok=True)
    for layout in LAYOUTS:
        for theme in THEMES:
            (out / f"{layout}-{theme}.svg").write_text(draw(layout, theme, data), encoding="utf-8")
    print(describe(data))


if __name__ == "__main__":
    main()
