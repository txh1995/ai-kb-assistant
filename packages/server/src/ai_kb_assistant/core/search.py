"""联网搜索：支持配置 Tavily / SerpAPI，未配置时免 Key 抓取 Bing / DuckDuckGo 结果页。"""

import html
import json
import re
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

SEARCH_TIMEOUT = 8
MAX_RESULTS = 5
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"
)


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str = ""


_TAG_PATTERN = re.compile(r"<[^>]+>")
_SCRIPT_PATTERN = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)


def _clean_text(value: str) -> str:
    text = html.unescape(_TAG_PATTERN.sub(" ", value or ""))
    return re.sub(r"\s+", " ", text).strip()


def _fetch(url: str, timeout: int = SEARCH_TIMEOUT) -> str:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept": "text/html,application/xhtml+xml",
        },
        method="GET",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(2_000_000)
        charset = response.headers.get_content_charset() or "utf-8"
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _normalize_url(url: str) -> str:
    value = html.unescape(url or "").strip()
    if value.startswith("//"):
        value = f"https:{value}"
    parsed = urllib.parse.urlparse(value)
    if "bing.com" in parsed.netloc and parsed.path.startswith("/ck/a"):
        params = urllib.parse.parse_qs(parsed.query)
        encoded = (params.get("u") or [""])[0]
        if encoded.startswith("a1"):
            encoded = encoded[2:]
        if encoded:
            try:
                import base64

                decoded = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
                value = decoded.decode("utf-8", errors="ignore")
            except Exception:  # noqa: BLE001 - 解析失败保留原链接
                pass
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        params = urllib.parse.parse_qs(parsed.query)
        target = (params.get("uddg") or [""])[0]
        if target:
            return target
    return value


def _parse_bing(page: str, limit: int) -> list[SearchResult]:
    results: list[SearchResult] = []
    parts = re.split(r'<li[^>]*class="[^"]*b_algo[^"]*"[^>]*>', page, flags=re.IGNORECASE)
    for part in parts[1:]:
        heading = re.search(
            r"<h2[^>]*>.*?<a[^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>",
            part,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if not heading:
            continue
        url = _normalize_url(heading.group(1))
        title = _clean_text(heading.group(2))
        if not url.startswith(("http://", "https://")) or not title:
            continue
        snippet_match = re.search(
            r"<p[^>]*>(.*?)</p>", part, flags=re.IGNORECASE | re.DOTALL
        ) or re.search(r'<div[^>]*class="[^"]*b_caption[^"]*"[^>]*>(.*?)</div>', part, flags=re.IGNORECASE | re.DOTALL)
        snippet = _clean_text(snippet_match.group(1)) if snippet_match else ""
        results.append(SearchResult(title=title, url=url, snippet=snippet[:300]))
        if len(results) >= limit:
            break
    return results


def _parse_duckduckgo(page: str, limit: int) -> list[SearchResult]:
    results: list[SearchResult] = []
    links = re.findall(
        r'<a[^>]*class="[^"]*result__a[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
        page,
        flags=re.IGNORECASE | re.DOTALL,
    )
    snippets = re.findall(
        r'<a[^>]*class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</a>',
        page,
        flags=re.IGNORECASE | re.DOTALL,
    )
    for index, (href, raw_title) in enumerate(links):
        url = _normalize_url(href)
        title = _clean_text(raw_title)
        if not url.startswith(("http://", "https://")) or not title:
            continue
        snippet = _clean_text(snippets[index]) if index < len(snippets) else ""
        results.append(SearchResult(title=title, url=url, snippet=snippet[:300]))
        if len(results) >= limit:
            break
    return results


def _post_json(url: str, payload: dict[str, object], headers: dict[str, str]) -> dict[str, object]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=SEARCH_TIMEOUT + 4) as response:
        return json.loads(response.read().decode("utf-8"))


def _get_json(url: str, headers: dict[str, str]) -> dict[str, object]:
    request = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(request, timeout=SEARCH_TIMEOUT + 4) as response:
        return json.loads(response.read().decode("utf-8"))


def _search_tavily(query: str, limit: int, api_key: str) -> list[SearchResult]:
    body = _post_json(
        "https://api.tavily.com/search",
        {"api_key": api_key, "query": query, "max_results": limit, "search_depth": "basic"},
        {"Authorization": f"Bearer {api_key}", "User-Agent": "ai-kb-assistant"},
    )
    results: list[SearchResult] = []
    for item in body.get("results") or []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        url = str(item.get("url") or "").strip()
        if not title or not url.startswith(("http://", "https://")):
            continue
        results.append(
            SearchResult(
                title=title,
                url=url,
                snippet=str(item.get("content") or "").strip()[:300],
            )
        )
        if len(results) >= limit:
            break
    return results


def _parse_serpapi(body: dict[str, object], limit: int) -> list[SearchResult]:
    results: list[SearchResult] = []
    for item in body.get("organic_results") or []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        url = str(item.get("link") or "").strip()
        if not title or not url.startswith(("http://", "https://")):
            continue
        results.append(
            SearchResult(
                title=title,
                url=url,
                snippet=str(item.get("snippet") or "").strip()[:300],
            )
        )
        if len(results) >= limit:
            break
    return results


def _search_serpapi(query: str, limit: int, api_key: str) -> list[SearchResult]:
    params = urllib.parse.urlencode(
        {"engine": "google", "q": query, "num": limit, "api_key": api_key}
    )
    body = _get_json(
        f"https://serpapi.com/search.json?{params}",
        {"User-Agent": "ai-kb-assistant"},
    )
    return _parse_serpapi(body, limit)


def search_web(
    query: str,
    limit: int = MAX_RESULTS,
    provider: str | None = None,
    api_key: str | None = None,
) -> list[SearchResult]:
    """按配置选择搜索来源：优先 Tavily / SerpAPI，否则回退 Bing / DuckDuckGo。"""
    query = query.strip()
    if not query:
        return []
    limit = max(1, min(limit, 8))
    encoded = urllib.parse.quote_plus(query)
    chosen = (provider or "auto").strip().lower()
    if chosen not in ("auto", "bing", "duckduckgo", "tavily", "serpapi"):
        chosen = "auto"
    key = (api_key or "").strip()

    tasks: list[tuple[str, Callable[[], list[SearchResult]]]] = []
    if chosen == "tavily" and key:
        tasks.append(("tavily", lambda: _search_tavily(query, limit, key)))
    elif chosen == "serpapi" and key:
        tasks.append(("serpapi", lambda: _search_serpapi(query, limit, key)))
    elif chosen == "auto" and key:
        tasks.append(("tavily", lambda: _search_tavily(query, limit, key)))
    if chosen in ("auto", "bing", "tavily", "serpapi"):
        tasks.append(
            (
                "bing",
                lambda: _parse_bing(
                    _fetch(f"https://www.bing.com/search?q={encoded}&setlang=zh-Hans&count={limit}"),
                    limit,
                ),
            )
        )
    if chosen in ("auto", "duckduckgo", "tavily", "serpapi"):
        tasks.append(
            (
                "duckduckgo",
                lambda: _parse_duckduckgo(
                    _fetch(f"https://html.duckduckgo.com/html/?q={encoded}"), limit
                ),
            )
        )
    for _name, run in tasks:
        try:
            results = run()
        except Exception:  # noqa: BLE001 - 单个搜索源失败时尝试下一个
            continue
        if results:
            return results
    return []


def format_search_results(query: str, results: list[SearchResult]) -> str:
    lines = [f"用户问题：{query}", "以下是实时联网搜索结果："]
    for index, item in enumerate(results, start=1):
        lines.append(f"[{index}] {item.title}")
        lines.append(f"链接：{item.url}")
        if item.snippet:
            lines.append(f"摘要：{item.snippet}")
    lines.append("请结合以上搜索结果回答，并在引用信息后附上对应来源链接。")
    return "\n".join(lines)
