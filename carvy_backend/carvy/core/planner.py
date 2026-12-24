"""Pure request planning: decide whether a turn needs tools or plain chat."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from carvy.skills import (
    DEFAULT_SKILL_CONTEXT_MAX_CHARS,
    Skill,
    default_skill_registry,
    format_skill_context,
)

BROWSER_SKILLS = {
    "browser_navigation",
    "form_filling",
    "data_extraction",
    "web_search",
    "advanced_workflows",
}

BROWSER_MODE_EMPTY_MESSAGE = (
    "Browser mode is on. Tell me what to do with your current Chrome tab."
)
BROWSER_DISABLED_MESSAGE = (
    "Browser control is turned off in Settings. Enable 'Browser Control & "
    "Automation' to let me read or control your browser."
)
EXTENSION_DISCONNECTED_MESSAGE = (
    "The Carvy Chrome extension isn't connected, so I can't see your current "
    "Chrome tab. Open Chrome, go to chrome://extensions, enable the "
    "'Carvy Browser Bridge' extension (Load unpacked from the "
    "carvy-browser-extension folder if it isn't listed), then try again."
)
GITHUB_TOKEN_MISSING_MESSAGE = "GitHub token is missing. Please check your .env file."
NOTION_TOKEN_MISSING_MESSAGE = (
    "Notion token is missing. Please add NOTION_TOKEN=ntn_... to carvy_backend/.env."
)

BROWSER_INTENT_RE = re.compile(
    r"\b("
    r"open\s+(?:the\s+|this\s+|my\s+|a\s+)?(?:website|url|page|site|browser|google|youtube|gmail|linkedin|new\s+tab|[a-z0-9-]+\.[a-z]{2,})"
    r"|go\s+to\s+(?:https?://|[a-z0-9-]+\.[a-z]{2,})"
    r"|search\s+(?:google|youtube|the\s+web|online|for)\b"
    r"|google\s+\S+"
    r"|youtube|gmail|linkedin"
    r"|find\s+.+\s+(?:videos?|emails?|websites?|articles?|online)"
    r"|across\s+multiple\s+(?:websites|sites|pages)"
    r"|(?:summarize|explain|describe|analy[sz]e|read)\s+(?:this|the\s+current|my\s+current|current|my)\s+(?:chrome\s+)?(?:website|page|site|article|tab)"
    r"|summarize\s+(?:this|the)\s+(?:website|page|site|article)"
    r"|read\s+(?:the\s+|this\s+|my\s+)?(?:current\s+)?(?:chrome\s+)?(?:page|tab|website|site|article)"
    r"|what(?:'s| is)\s+on\s+(?:this|my|the)\s+(?:page|tab)"
    r"|play\s+.+\s+(?:on\s+youtube|video|song|music)"
    r"|click\s+(?:on\s+|the\s+)?\S+"
    r"|scroll\s+(?:up|down)"
    r"|(?:switch|go)\s+to\s+(?:the\s+|my\s+)?(?:next|previous|prev|first|second|third|fourth|fifth|last|\d+(?:st|nd|rd|th)?)\s+tab"
    r"|close\s+(?:this|the|current)\s+tab"
    r"|reload\s+(?:the\s+)?(?:page|tab)"
    r"|type\s+.+\s+(?:in|into)\b"
    r"|fill\s+(?:in\s+|out\s+|the\s+)?\S+"
    r"|close\s+(?:(?:the\s+)?(?:browser|chrome|edge)|it\b)"
    r"|browse(?:r)?\b"
    r")\b",
    re.IGNORECASE,
)

# Requests that specifically mean the user's own, currently-open Chrome. If the
# extension is not connected we must not silently fall back to a separate
# Playwright browser (it would read the wrong page).
CURRENT_BROWSER_RE = re.compile(
    r"("
    r"\b(?:current|this|my|active|the\s+open)\s+(?:chrome\s+)?(?:tab|page|window|website|site)\b"
    r"|\bmy\s+chrome\b"
    r"|\bchrome\b"
    r")",
    re.IGNORECASE,
)

GITHUB_INTENT_RE = re.compile(
    r"\b("
    r"github"
    r"|repo(?:sitory|sitories)?"
    r"|create\s+(?:a\s+)?repo"
    r"|pull\s+request|\bprs?\b"
    r"|(?:create|open|list|close|check|my)\s+(?:an?\s+|my\s+)?issues?"
    r"|push\s+to\s+(?:github|repo)"
    r"|commit(?:s)?\b"
    r"|branches?\b"
    r"|github\s+(?:account|profile|user|username|handle)"
    r")\b",
    re.IGNORECASE,
)

NOTION_INTENT_RE = re.compile(
    r"\b("
    r"notion"
    r"|notion\s+(?:page|database|workspace|notes?)"
    r")\b",
    re.IGNORECASE,
)

DESKTOP_OBSERVE_RE = re.compile(
    r"\b("
    r"(?:look|check|see|view|inspect|read|explain|describe|analy[sz]e|what(?:'s|\s+is))\s+(?:at\s+)?(?:on\s+)?(?:my|the)\s+screen"
    r"|what\s+(?:is|am\s+i)\s+(?:looking\s+at|showing|on\s+(?:my|the)\s+screen)"
    r"|(?:take|grab|capture)\s+(?:a\s+)?screenshot"
    r"|find\s+(?:the\s+|a\s+)?(?:[a-z0-9_-]+\s+){0,3}(?:button|icon|menu|dialog|popup|modal|checkbox|radio|slider|textbox|input|field|window)"
    r")\b",
    re.IGNORECASE,
)

DESKTOP_CONTROL_RE = re.compile(
    r"\b("
    r"(?:open|launch|start|switch\s+to|focus)\s+(?:this|the|my|a)?\s*(?:file|folder|directory|document|app|application|program|window|chrome|edge|firefox|notepad|explorer|terminal|calculator|settings)"
    r"|(?:click|double[- ]click|right[- ]click|press|hit|type|drag|drop|scroll)\s+(?:on\s+|the\s+|at\s+)?(?:that|this|the|my|a)?\s*(?:button|icon|file|folder|window|dialog|key|shortcut|hotkey|screen|desktop|mouse)"
    r"|(?:move|drag)\s+(?:the\s+)?(?:mouse|cursor|window)"
    r"|(?:press|hit)\s+(?:the\s+)?(?:enter|escape|esc|tab|space|backspace|delete|ctrl|alt|shift|win|f\d{1,2})"
    r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Plan:
    prompt: str
    use_tools: bool = False
    include_browser: bool = False
    include_github: bool = False
    include_notion: bool = False
    desktop_observe: bool = False
    desktop_control: bool = False
    force_browser: bool = False
    current_browser_requested: bool = False
    skills: tuple[Skill, ...] = ()
    skill_context: str | None = None
    early_message: str | None = None


def build_plan(
    prompt: str,
    *,
    browser_control_enabled: bool,
    extension_connected: bool,
    github_token: str | None,
    notion_token: str | None,
    skill_selector=default_skill_registry.select,
    skill_context_max_chars: int = DEFAULT_SKILL_CONTEXT_MAX_CHARS,
    route_override: Any | None = None,
) -> Plan:
    """Build a side-effect-free plan for one user turn."""
    prompt = (prompt or "").strip()
    if not prompt:
        return Plan(prompt="")

    force_browser = False
    lower_prompt = prompt.lower()
    for prefix in ("/browser", "/chrome"):
        if lower_prompt == prefix or lower_prompt.startswith(prefix + " "):
            prompt = prompt[len(prefix) :].strip()
            force_browser = True
            break
    if not prompt:
        return Plan(prompt="", early_message=BROWSER_MODE_EMPTY_MESSAGE)

    current_browser_requested = force_browser or bool(
        CURRENT_BROWSER_RE.search(prompt)
    )
    wants_github = bool(GITHUB_INTENT_RE.search(prompt))
    wants_notion = bool(NOTION_INTENT_RE.search(prompt))
    wants_browser = force_browser or bool(BROWSER_INTENT_RE.search(prompt))
    wants_desktop_observe = bool(DESKTOP_OBSERVE_RE.search(prompt))
    wants_desktop_control = bool(DESKTOP_CONTROL_RE.search(prompt))
    if wants_desktop_control:
        wants_desktop_observe = True
    if route_override is not None and not (
        wants_github
        or wants_notion
        or wants_browser
        or wants_desktop_observe
        or wants_desktop_control
    ):
        wants_github = bool(getattr(route_override, "github", False))
        wants_notion = bool(getattr(route_override, "notion", False))
        wants_browser = bool(getattr(route_override, "browser", False))
    selected_skills = list(skill_selector(prompt))

    browser_skill_selected = bool(
        {skill.name for skill in selected_skills} & BROWSER_SKILLS
    )
    # Don't attach browser tools to a pure Notion/GitHub request even if the
    # skill scorer guessed a browser skill; extra tools confuse the model and
    # waste context. Browser tools are only added when the prompt clearly asks
    # for web/browser work.
    include_browser = wants_browser or (
        browser_skill_selected
        and not (wants_notion or wants_github or wants_desktop_control)
    )
    if not include_browser:
        selected_skills = [
            skill for skill in selected_skills if skill.name not in BROWSER_SKILLS
        ]

    use_tools = (
        wants_github
        or wants_notion
        or include_browser
        or wants_desktop_observe
        or wants_desktop_control
    )
    if not use_tools:
        # Tool instructions in a plain-chat turn would tell the model to call
        # tools that are not exposed. Keep only chat-compatible skills.
        selected_skills = [
            skill for skill in selected_skills if skill.mode != "tools"
        ]

    if include_browser and not browser_control_enabled:
        return Plan(prompt=prompt, early_message=BROWSER_DISABLED_MESSAGE)

    if include_browser and current_browser_requested and not extension_connected:
        return Plan(prompt=prompt, early_message=EXTENSION_DISCONNECTED_MESSAGE)

    if wants_github and not github_token:
        return Plan(prompt=prompt, early_message=GITHUB_TOKEN_MISSING_MESSAGE)

    if wants_notion and not notion_token:
        return Plan(prompt=prompt, early_message=NOTION_TOKEN_MISSING_MESSAGE)

    skill_context = format_skill_context(
        selected_skills, max_chars=skill_context_max_chars
    )

    return Plan(
        prompt=prompt,
        use_tools=use_tools,
        include_browser=include_browser,
        include_github=wants_github,
        include_notion=wants_notion,
        desktop_observe=wants_desktop_observe,
        desktop_control=wants_desktop_control,
        force_browser=force_browser,
        current_browser_requested=current_browser_requested,
        skills=tuple(selected_skills),
        skill_context=skill_context,
    )
