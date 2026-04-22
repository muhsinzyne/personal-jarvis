import asyncio
import re
import tempfile
import os
from dataclasses import dataclass, field
from typing import Optional

try:
    from playwright.async_api import async_playwright, Browser, Page
    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    PLAYWRIGHT_AVAILABLE = False


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str


@dataclass
class PageContent:
    url: str
    title: str
    text: str


@dataclass
class ResearchResult:
    topic: str
    sources: list[PageContent] = field(default_factory=list)
    summary: str = ""


class BrowserManager:
    def __init__(self):
        self._playwright = None
        self._browser: Optional[object] = None
        self._page: Optional[object] = None
        self._lock = asyncio.Lock()

    async def _ensure_browser(self):
        if not PLAYWRIGHT_AVAILABLE:
            raise RuntimeError("Playwright not installed.")
        if not self._browser:
            self._playwright = await async_playwright().start()
            self._browser = await self._playwright.chromium.launch(
                headless=False,
                args=["--no-sandbox"]
            )
        if not self._page or self._page.is_closed():
            context = await self._browser.new_context(
                user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            )
            self._page = await context.new_page()

    async def search(self, query: str) -> list[SearchResult]:
        async with self._lock:
            await self._ensure_browser()
            url = f"https://html.duckduckgo.com/html/?q={query.replace(' ', '+')}"
            await self._page.goto(url, wait_until="domcontentloaded", timeout=30000)
            results = await self._page.evaluate("""
                () => {
                    const items = document.querySelectorAll('.result');
                    const out = [];
                    for (let i = 0; i < Math.min(5, items.length); i++) {
                        const a = items[i].querySelector('.result__a');
                        const snip = items[i].querySelector('.result__snippet');
                        if (a) out.push({
                            title: a.innerText,
                            url: a.href,
                            snippet: snip ? snip.innerText : ''
                        });
                    }
                    return out;
                }
            """)
            return [SearchResult(**r) for r in results]

    async def visit(self, url: str) -> PageContent:
        async with self._lock:
            await self._ensure_browser()
            await self._page.goto(url, wait_until="domcontentloaded", timeout=30000)
            title = await self._page.title()
            text = await self._page.evaluate("""
                () => {
                    const sel = 'main, article, [role="main"], body';
                    const el = document.querySelector(sel);
                    if (!el) return document.body.innerText;
                    const remove = el.querySelectorAll('nav, footer, header, aside, script, style, [aria-hidden="true"]');
                    remove.forEach(r => r.remove());
                    return el.innerText;
                }
            """)
            return PageContent(url=url, title=title, text=text[:5000])

    async def screenshot(self, url: str, path: Optional[str] = None) -> str:
        async with self._lock:
            await self._ensure_browser()
            await self._page.goto(url, wait_until="domcontentloaded", timeout=30000)
            if not path:
                path = tempfile.mktemp(suffix=".png")
            await self._page.screenshot(path=path, full_page=True)
            return path

    async def research(self, topic: str) -> ResearchResult:
        results = await self.search(topic)
        sources = []
        for r in results[:3]:
            try:
                page = await self.visit(r.url)
                sources.append(page)
            except Exception:
                pass
        summary = "\n\n".join(
            f"**{s.title}** ({s.url})\n{s.text[:800]}" for s in sources
        )
        return ResearchResult(topic=topic, sources=sources, summary=summary)

    async def click_element(self, selector: str) -> dict:
        async with self._lock:
            await self._ensure_browser()
            try:
                await self._page.click(selector, timeout=10000)
                return {"success": True}
            except Exception as e:
                return {"success": False, "error": str(e)}

    async def type_text(self, text: str) -> dict:
        async with self._lock:
            await self._ensure_browser()
            try:
                await self._page.keyboard.type(text)
                return {"success": True}
            except Exception as e:
                return {"success": False, "error": str(e)}

    async def take_screenshot(self) -> bytes:
        async with self._lock:
            await self._ensure_browser()
            return await self._page.screenshot()

    async def navigate(self, url: str) -> dict:
        async with self._lock:
            await self._ensure_browser()
            await self._page.goto(url, wait_until="domcontentloaded", timeout=30000)
            return {"title": await self._page.title()}

    async def close(self):
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
        self._browser = None
        self._page = None
        self._playwright = None


_browser_manager: Optional[BrowserManager] = None


def get_browser() -> BrowserManager:
    global _browser_manager
    if _browser_manager is None:
        _browser_manager = BrowserManager()
    return _browser_manager
