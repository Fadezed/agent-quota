"""The plans we know by name: name, logo character, brand colour (None = text colour)."""

# id: (short name, logo code point in the bundled font, dark colour, light colour)
PLANS = {
    "claude": ("claude", 0xF8D0, "#D97757", "#C15F3C"),
    "codex": ("codex", 0xF8D1, None, None),
    "agy": ("agy", 0xF8D2, "#5B9DFF", "#2F74E0"),
    "cursor": ("cursor", 0xF8D3, None, None),
    "copilot": ("copilot", 0xF8D4, None, None),
    "kimi": ("kimi", 0xF8D5, None, None),
    "moonshot": ("moonshot", 0xF8E9, None, None),
    "qoder": ("qoder", 0xF8E8, "#3FCF8E", "#12905A"),
    "qoder-cn": ("qoder", 0xF8E8, "#3FCF8E", "#12905A"),
    "glm": ("glm", 0xF8D6, "#6E8BFF", "#3859FF"),
    "deepseek": ("deepseek", 0xF8D7, "#6F88FF", "#4D6BFE"),
    "minimax": ("minimax", 0xF8D8, "#F2604F", "#D9382F"),
    "qwen": ("qwen", 0xF8D9, "#8E8BFF", "#615CED"),
    "grok": ("grok", 0xF8DA, None, None),
    "openrouter": ("openrouter", 0xF8DB, "#94A3B8", "#5B6B80"),
    "doubao": ("doubao", 0xF8DC, "#5AA0FF", "#1E6FE0"),
    "mimo": ("mimo", 0xF8DD, "#FF8A3D", "#E06000"),
    "stepfun": ("step", 0xF8DE, "#4FA3FF", "#0A6FD8"),
    "siliconflow": ("siliconflow", 0xF8DF, "#A77BFF", "#6E29F6"),
    "windsurf": ("windsurf", 0xF8E0, None, None),
    "kiro": ("kiro", 0xF8E1, "#A98BFF", "#7A45F0"),
    "ollama": ("ollama", 0xF8E2, None, None),
    "mistral": ("mistral", 0xF8E3, "#FA7B3A", "#E05A0C"),
    "perplexity": ("pplx", 0xF8E4, "#3FB8C4", "#1B7F8B"),
    "devin": ("devin", 0xF8E5, None, None),
    "opencode": ("opencode", 0xF8E6, None, None),
    "augment": ("augment", None, None, None),
    "bedrock": ("bedrock", 0xF8E7, "#3FBF8F", "#0B8A62"),
}

# What other tools call the same plan.
ALIASES = {
    "antigravity": "agy", "gemini": "agy", "openai": "codex", "chatgpt": "codex", "anthropic": "claude",
    "zai": "glm", "z.ai": "glm", "zhipu": "glm", "bigmodel": "glm", "moonshot": "kimi",
    "alibaba": "qwen", "alibaba-coding-plan": "qwen", "alibaba-token-plan": "qwen", "qwencloud": "qwen", "qwen-cloud": "qwen",
    "volcengine": "doubao", "github-copilot": "copilot", "githubcopilot": "copilot", "xai": "grok",
    "grok-build": "cursor", "volcano": "doubao", "ark": "doubao", "bailian": "qwen",
}


def known(name):
    name = str(name).lower().strip()
    return ALIASES.get(name, name)
