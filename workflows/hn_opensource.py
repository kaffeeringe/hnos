"""Mastodon bot: posts popular HackerNews open-source stories with #OpenSource."""

import json
import os
import re

import httpx
import mistralai.workflows as workflows
from mistralai.client import Mistral
from pydantic import BaseModel, Field

HN_BASE = os.environ.get("HN_BASE_URL", "https://hacker-news.firebaseio.com/v0")
MASTODON_BASE = os.environ.get("MASTODON_BASE_URL", "https://mastodon.social")
MAX_STATUS_LEN = 500

SELECTION_PROMPT = """Du bist der Redakteur eines Mastodon-Bots über Open Source.

Wähle aus den folgenden HackerNews-Stories diejenige aus, die am deutlichsten \
zum Thema Open Source passt (Open-Source-Projekt, -Lizenz, -Community, -Release; \
nicht: proprietäre Produkte, reine Startup-News ohne Open-Source-Bezug). \
Wähle nur aus den Story-IDs, die in "bereits_gestellt" NICHT enthalten sind. \
Wenn keine Story passt, wähle keine.

Schreibe dann einen deutschen Mastodon-Post mit maximal 450 Zeichen:
- Titel der Story (übersetzt, falls englisch)
- 1-2 Sätze deutsche Einordnung, nur mit Fakten aus Titel und Metadaten; \
erfinde nichts
- Der Link zur Story (url oder hn_kommentare)
- Am Ende der Hashtag #OpenSource

Antworte NUR mit JSON:
{{"story_id": <id oder null>, "text": "<post-text oder leer>"}}

Stories:
{stories}

bereits_gestellt (IDs bereits geposteter Stories):
{posted}"""


class BotInput(BaseModel):
    dry_run: bool = True
    min_score: int = 100
    candidate_count: int = 15
    history_count: int = 40


class BotResult(BaseModel):
    posted: bool = False
    dry_run: bool = True
    story_id: int | None = None
    story_title: str | None = None
    status_url: str | None = None
    reason: str | None = None
    candidates_seen: int = 0


def extract_story_ids(texts: list[str]) -> set[int]:
    """Extract HackerNews story ids the bot already posted, from status texts.

    The bot appends a hidden marker line "?hn=<id>" to every post.
    """
    ids: set[int] = set()
    for text in texts:
        for match in re.finditer(r"\?hn=(\d+)", text):
            ids.add(int(match.group(1)))
    return ids


def parse_selection(raw: str) -> dict:
    """Parse the model's JSON answer; tolerate code fences."""
    raw = raw.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", raw, re.DOTALL)
    if fence:
        raw = fence.group(1).strip()
    return json.loads(raw)


@workflows.activity()
async def fetch_top_stories(min_score: int, candidate_count: int) -> list[dict]:
    async with httpx.AsyncClient(timeout=30) as client:
        top = (await client.get(f"{HN_BASE}/topstories.json")).json()
        stories: list[dict] = []
        for story_id in top[:60]:
            item = (await client.get(f"{HN_BASE}/item/{story_id}.json")).json()
            if not item or item.get("type") != "story" or item.get("dead") or item.get("deleted"):
                continue
            if item.get("score", 0) < min_score:
                continue
            stories.append(
                {
                    "id": item["id"],
                    "titel": item.get("title", ""),
                    "url": item.get("url") or "",
                    "punkte": item.get("score", 0),
                    "hn_kommentare": f"https://news.ycombinator.com/item?id={item['id']}",
                }
            )
            if len(stories) >= candidate_count:
                break
    return stories


@workflows.activity()
async def fetch_posted_story_ids(history_count: int) -> set[int]:
    token = os.environ.get("MASTODON_TOKEN")
    account_id = os.environ.get("MASTODON_ACCOUNT_ID")
    if not token or not account_id:
        return set()
    async with httpx.AsyncClient(
        timeout=30, headers={"Authorization": f"Bearer {token}"}
    ) as client:
        resp = await client.get(
            f"{MASTODON_BASE}/api/v1/accounts/{account_id}/statuses",
            params={"limit": min(history_count, 40), "exclude_replies": "true"},
        )
        resp.raise_for_status()
        texts = [s.get("content", "") for s in resp.json()]
    return extract_story_ids(texts)


@workflows.activity()
async def select_story_and_write_post(
    stories: list[dict], posted_ids: list[int]
) -> dict | None:
    if not stories:
        return None
    prompt = SELECTION_PROMPT.format(
        stories=json.dumps(stories, ensure_ascii=False, indent=2),
        posted=json.dumps(sorted(posted_ids)) if posted_ids else "[]",
    )
    client = Mistral()
    response = await client.chat.complete_async(
        model="mistral-small-latest",
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
    )
    choice = parse_selection(response.choices[0].message.content)
    if not choice.get("story_id") or not choice.get("text"):
        return None
    by_id = {s["id"]: s for s in stories}
    story = by_id.get(int(choice["story_id"]))
    if not story:
        return None
    return {"story": story, "text": choice["text"].strip()}


@workflows.activity()
async def post_status(text: str, story_id: int, dry_run: bool) -> dict:
    status = f"{text}\n\n?hn={story_id}"
    if len(status) > MAX_STATUS_LEN:
        raise ValueError(
            f"Status too long: {len(status)} chars (max {MAX_STATUS_LEN})"
        )
    if dry_run:
        return {"dry_run": True, "url": None, "status": status}
    token = os.environ["MASTODON_TOKEN"]
    async with httpx.AsyncClient(
        timeout=30,
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": f"hnos-{story_id}"},
    ) as client:
        resp = await client.post(
            f"{MASTODON_BASE}/api/v1/statuses",
            json={"status": status, "visibility": "public"},
        )
        resp.raise_for_status()
        data = resp.json()
    return {"dry_run": False, "url": data.get("url"), "status": status}


@workflows.workflow.define(name="hn-opensource-bot")
class HnOpensourceBot:
    @workflows.workflow.entrypoint
    async def run(self, input: BotInput) -> BotResult:
        stories = await fetch_top_stories(input.min_score, input.candidate_count)
        if not stories:
            return BotResult(reason="no candidates above min_score", candidates_seen=0)
        posted_ids = await fetch_posted_story_ids(input.history_count)
        selection = await select_story_and_write_post(stories, sorted(posted_ids))
        if selection is None:
            return BotResult(
                reason="no suitable new open-source story", candidates_seen=len(stories)
            )
        story = selection["story"]
        result = await post_status(selection["text"], story["id"], input.dry_run)
        return BotResult(
            posted=not result["dry_run"],
            dry_run=result["dry_run"],
            story_id=story["id"],
            story_title=story["titel"],
            status_url=result["url"],
            reason="posted" if not result["dry_run"] else "dry run",
            candidates_seen=len(stories),
        )
