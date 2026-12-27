---
name: web_research
description: "Enhanced async web research with Google + DuckDuckGo + deep page scraping"
version: "1.0.0"
author: "Antigravity Built-in"
tools:
  - web_search
  - deep_scrape
  - google_search
dependencies:
  pip:
    - httpx
    - duckduckgo-search
    - trafilatura
    - beautifulsoup4
---
# Web Research Skill

Provides enhanced web search capabilities combining Google and DuckDuckGo results with deep page content extraction.

## Tools

### `web_search`
Search the web using DuckDuckGo and Google simultaneously.
- **params**: `{"query": "search query", "max_results": 5}`
- Returns formatted search results with titles, URLs, and snippets

### `deep_scrape`
Extract full content from a web page URL.
- **params**: `{"url": "https://example.com"}`
- Uses trafilatura for clean text extraction, falls back to BeautifulSoup

### `google_search`
Search Google directly via HTTP scraping.
- **params**: `{"query": "search query", "max_results": 5}`

## Usage
The agent will automatically use this skill when tasks require internet research, documentation lookup, or finding solutions to errors.
