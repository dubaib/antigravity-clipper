#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Antigravity Clipper — Zero-token, 100% local selective conversation exporter
for Google Antigravity (~/.gemini/antigravity/brain/*/transcript*.jsonl).

Zero third-party dependencies (Python 3.9+ standard library only).
"""

import argparse
import base64
from datetime import datetime
import glob
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
import re
import sys
import urllib.parse
import webbrowser

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_BRAIN_ROOTS = [
    os.path.expanduser("~/.gemini/antigravity/brain"),
    os.path.expanduser("~/.gemini/antigravity-cli/brain"),
    os.path.expanduser("~/.gemini/antigravity-ide/brain"),
]

USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)
WIN_PATH_RE = re.compile(r"[A-Za-z]:\\(?:[^\s<>\"'|*?\r\n\\]+\\)*[^\s<>\"'|*?\r\n\\]*")
FILE_URI_RE = re.compile(r"file:///[^\s\)\"'>]+")
UNIX_HOME_RE = re.compile(r"/(?:Users|home)/[^\s<>\"'|*?\r\n]+")
IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


# ---------------------------------------------------------------------------
# Transcript discovery & parsing
# ---------------------------------------------------------------------------
def get_brain_roots(extra_dirs: list[str] | None = None) -> list[str]:
    roots = []
    for d in (extra_dirs or []) + DEFAULT_BRAIN_ROOTS:
        if d:
            norm = os.path.abspath(os.path.expanduser(d))
            if os.path.isdir(norm) and norm not in roots:
                roots.append(norm)
    return roots


def find_transcript_file(conv_dir: str) -> str | None:
    logs_dir = os.path.join(conv_dir, ".system_generated", "logs")
    for name in ("transcript_full.jsonl", "transcript.jsonl"):
        p = os.path.join(logs_dir, name)
        if os.path.isfile(p) and os.path.getsize(p) > 0:
            return p
    return None


def extract_clean_user_text(raw: str) -> str:
    if not raw:
        return ""
    m = USER_REQ_RE.search(raw)
    if m:
        return m.group(1).strip()
    # Fallback: strip trailing metadata/system blocks if tags absent
    cleaned = re.sub(r"<ADDITIONAL_METADATA>.*", "", raw, flags=re.DOTALL)
    cleaned = re.sub(r"<USER_SETTINGS_CHANGE>.*", "", cleaned, flags=re.DOTALL)
    return cleaned.strip()


def format_iso_time(iso_str: str | None) -> str:
    if not iso_str:
        return ""
    try:
        s = iso_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(s).astimezone()
        return dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(iso_str)[:16].replace("T", " ")


def summarize_conversation(conv_dir: str) -> dict | None:
    tfile = find_transcript_file(conv_dir)
    if not tfile:
        return None
    conv_id = os.path.basename(conv_dir)
    first_user_text = ""
    first_time = ""
    last_time = ""
    turn_count = 0

    try:
        with open(tfile, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                ts = obj.get("created_at") or ""
                if ts:
                    if not first_time:
                        first_time = ts
                    last_time = ts
                if obj.get("type") == "USER_INPUT":
                    turn_count += 1
                    if not first_user_text:
                        txt = extract_clean_user_text(obj.get("content", ""))
                        if txt:
                            first_user_text = " ".join(txt.split())[:100]
                        elif obj.get("media"):
                            first_user_text = "[Image message]"
    except Exception:
        return None

    if turn_count == 0:
        return None

    mtime = os.path.getmtime(tfile)
    return {
        "id": conv_id,
        "path": conv_dir,
        "title": first_user_text or f"Conversation {conv_id[:8]}",
        "turns": turn_count,
        "created_at": format_iso_time(first_time),
        "updated_at": format_iso_time(last_time) or datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M"),
        "mtime": mtime,
        "size_kb": round(os.path.getsize(tfile) / 1024, 1),
    }


def list_conversations(roots: list[str]) -> list[dict]:
    items = []
    seen = set()
    for root in roots:
        for entry in glob.glob(os.path.join(root, "*")):
            if not os.path.isdir(entry):
                continue
            cid = os.path.basename(entry)
            if cid in seen:
                continue
            info = summarize_conversation(entry)
            if info:
                seen.add(cid)
                items.append(info)
    items.sort(key=lambda x: x["mtime"], reverse=True)
    return items


def parse_conversation_turns(conv_dir: str) -> dict:
    """
    Group raw JSONL events into clean user-assistant turns.
    Each turn contains:
      index, timestamp, user_text, user_media, assistant_replies (list of visible text),
      thinking_blocks, tool_calls, model, tokens
    """
    tfile = find_transcript_file(conv_dir)
    if not tfile:
        raise FileNotFoundError(f"No transcript found in {conv_dir}")

    turns = []
    cur = None

    with open(tfile, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue

            etype = obj.get("type")
            if etype == "USER_INPUT":
                if cur is not None:
                    turns.append(cur)
                user_text = extract_clean_user_text(obj.get("content", ""))
                media_list = []
                for m in obj.get("media") or []:
                    uri = m.get("uri") or ""
                    if uri:
                        media_list.append({
                            "uri": uri,
                            "mime_type": m.get("mime_type") or mimetypes.guess_type(uri)[0] or "image/png",
                            "exists": os.path.isfile(uri),
                            "name": os.path.basename(uri),
                        })
                cur = {
                    "index": len(turns) + 1,
                    "timestamp": format_iso_time(obj.get("created_at")),
                    "user_text": user_text,
                    "user_media": media_list,
                    "assistant_parts": [],
                    "thinking_parts": [],
                    "tool_calls": [],
                    "model": "",
                    "input_tokens": 0,
                    "output_tokens": 0,
                }
            elif etype == "PLANNER_RESPONSE" and cur is not None:
                if obj.get("model"):
                    cur["model"] = obj["model"]
                cur["input_tokens"] += int(obj.get("input_tokens") or 0)
                cur["output_tokens"] += int(obj.get("output_tokens") or 0)

                content = (obj.get("content") or "").strip()
                if content:
                    cur["assistant_parts"].append(content)

                thinking = (obj.get("thinking") or "").strip()
                if thinking:
                    cur["thinking_parts"].append(thinking)

                for tc in obj.get("tool_calls") or []:
                    if isinstance(tc, dict):
                        name = tc.get("name") or "tool"
                        args = tc.get("args") or {}
                        summary = args.get("toolSummary") or args.get("Path") or args.get("query") or args.get("focus") or ""
                        cur["tool_calls"].append({"name": name, "summary": str(summary)[:120]})

    if cur is not None:
        turns.append(cur)

    # Finalize combined strings
    for t in turns:
        t["assistant_text"] = "\n\n".join(t["assistant_parts"]).strip()
        t["thinking_text"] = "\n\n---\n\n".join(t["thinking_parts"]).strip()
        del t["assistant_parts"]
        del t["thinking_parts"]

    title = turns[0]["user_text"].splitlines()[0][:80] if turns and turns[0]["user_text"] else os.path.basename(conv_dir)[:12]
    return {
        "id": os.path.basename(conv_dir),
        "title": title,
        "turn_count": len(turns),
        "turns": turns,
    }


# ---------------------------------------------------------------------------
# Privacy redaction & Exporters (Markdown / Self-Contained HTML)
# ---------------------------------------------------------------------------
def apply_redaction(text: str, opts: dict) -> str:
    if not text:
        return text
    out = text
    if opts.get("redact_paths"):
        out = FILE_URI_RE.sub("[LOCAL_FILE]", out)
        out = WIN_PATH_RE.sub("[LOCAL_PATH]", out)
        out = UNIX_HOME_RE.sub("[LOCAL_PATH]", out)
    if opts.get("redact_ips"):
        out = IPV4_RE.sub("[IP_REDACTED]", out)
    if opts.get("redact_emails"):
        out = EMAIL_RE.sub("[EMAIL_REDACTED]", out)
    custom_raw = (opts.get("custom_redact") or "").strip()
    if custom_raw:
        words = [w.strip() for w in re.split(r"[,，;\n]+", custom_raw) if w.strip()]
        for w in words:
            out = re.sub(re.escape(w), "[REDACTED]", out, flags=re.IGNORECASE)
    return out


def encode_media_data_uri(uri: str, mime_type: str) -> str | None:
    if not uri or not os.path.isfile(uri):
        return None
    try:
        # Avoid giant blobs > 10MB
        if os.path.getsize(uri) > 10 * 1024 * 1024:
            return None
        with open(uri, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        return f"data:{mime_type};base64,{b64}"
    except Exception:
        return None


def export_markdown(conv: dict, selected_indices: set[int], opts: dict) -> str:
    title = apply_redaction(opts.get("custom_title") or conv["title"], opts)
    lines = [
        f"# {title}",
        "",
        f"> Exported locally with **Antigravity Clipper** (0 tokens) · {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "",
        "---",
        "",
    ]

    inc_user = opts.get("include_user", True)
    inc_ai = opts.get("include_assistant", True)
    inc_think = opts.get("include_thinking", False)
    inc_tools = opts.get("include_tools", False)
    inc_ts = opts.get("include_timestamps", True)

    exported_no = 0
    for t in conv["turns"]:
        if t["index"] not in selected_indices:
            continue
        exported_no += 1
        ts_badge = f" · `{t['timestamp']}`" if (inc_ts and t.get("timestamp")) else ""

        if inc_user:
            utxt = apply_redaction(t["user_text"], opts)
            lines.append(f"## Q{exported_no} · User{ts_badge}")
            lines.append("")
            if utxt:
                lines.append(utxt)
            if t["user_media"]:
                media_names = ", ".join(m["name"] for m in t["user_media"])
                lines.append(f"\n*(Attached image: {media_names})*")
            lines.append("")

        if inc_think and t["thinking_text"]:
            th = apply_redaction(t["thinking_text"], opts)
            lines.append("<details>")
            lines.append("<summary>Thinking Process</summary>")
            lines.append("")
            lines.append(th)
            lines.append("")
            lines.append("</details>")
            lines.append("")

        if inc_tools and t["tool_calls"]:
            lines.append("<details>")
            lines.append(f"<summary>Tool Calls ({len(t['tool_calls'])})</summary>")
            lines.append("")
            for tc in t["tool_calls"]:
                s = apply_redaction(tc["summary"], opts)
                lines.append(f"- `{tc['name']}`" + (f": {s}" if s else ""))
            lines.append("")
            lines.append("</details>")
            lines.append("")

        if inc_ai and t["assistant_text"]:
            atxt = apply_redaction(t["assistant_text"], opts)
            lines.append("### Assistant")
            lines.append("")
            lines.append(atxt)
            lines.append("")

        lines.append("---")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def export_html(conv: dict, selected_indices: set[int], opts: dict) -> str:
    """
    Build a 100% self-contained, zero-CDN, print-ready standalone HTML file
    with clean embedded Markdown renderer so recipients can open it offline
    on any phone or desktop browser, or Print -> Save as PDF cleanly.
    """
    title = apply_redaction(opts.get("custom_title") or conv["title"], opts)
    inc_user = opts.get("include_user", True)
    inc_ai = opts.get("include_assistant", True)
    inc_think = opts.get("include_thinking", False)
    inc_tools = opts.get("include_tools", False)
    inc_media = opts.get("include_media", True)
    inc_ts = opts.get("include_timestamps", True)

    payload_turns = []
    for t in conv["turns"]:
        if t["index"] not in selected_indices:
            continue
        embedded_images = []
        if inc_media and t["user_media"]:
            for m in t["user_media"]:
                data_uri = encode_media_data_uri(m["uri"], m["mime_type"])
                if data_uri:
                    embedded_images.append({"name": m["name"], "src": data_uri})

        payload_turns.append({
            "timestamp": t["timestamp"] if inc_ts else "",
            "user": apply_redaction(t["user_text"], opts) if inc_user else "",
            "images": embedded_images if inc_user else [],
            "assistant": apply_redaction(t["assistant_text"], opts) if inc_ai else "",
            "thinking": apply_redaction(t["thinking_text"], opts) if inc_think else "",
            "tools": [
                {"name": tc["name"], "summary": apply_redaction(tc["summary"], opts)}
                for tc in t["tool_calls"]
            ] if inc_tools else [],
        })

    data_json = json.dumps(
        {
            "title": title,
            "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "turns": payload_turns,
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    esc_title = html.escape(title)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{esc_title}</title>
<style>
  :root {{
    --bg: #f6f8fb; --card: #ffffff; --text: #1f2937; --muted: #64748b;
    --border: #e2e8f0; --user-bg: #eef6ff; --user-bdr: #93c5fd;
    --accent: #1d4ed8; --code-bg: #0f172a; --code-fg: #e2e8f0;
    --inline-code-bg: #f1f5f9; --inline-code-fg: #be123c;
  }}
  [data-theme="dark"] {{
    --bg: #0b1120; --card: #111827; --text: #e5e7eb; --muted: #94a3b8;
    --border: #1f2937; --user-bg: #172554; --user-bdr: #2563eb;
    --accent: #60a5fa; --code-bg: #020617; --code-fg: #e2e8f0;
    --inline-code-bg: #1e293b; --inline-code-fg: #fda4af;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; background: var(--bg); color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif;
    line-height: 1.68; font-size: 15px;
  }}
  .wrap {{ max-width: 860px; margin: 0 auto; padding: 28px 18px 60px; }}
  header {{
    background: var(--card); border: 1px solid var(--border); border-radius: 14px;
    padding: 20px 24px; margin-bottom: 20px; display: flex; justify-content: space-between;
    align-items: flex-start; gap: 16px; flex-wrap: wrap;
  }}
  header h1 {{ margin: 0 0 6px; font-size: 20px; color: var(--text); }}
  .meta {{ font-size: 12.5px; color: var(--muted); }}
  .actions {{ display: flex; gap: 8px; }}
  .btn {{
    border: 1px solid var(--border); background: var(--card); color: var(--text);
    padding: 6px 12px; border-radius: 8px; cursor: pointer; font-size: 13px;
  }}
  .btn:hover {{ border-color: var(--accent); color: var(--accent); }}
  .turn {{ margin-bottom: 18px; }}
  .bubble {{
    border-radius: 12px; padding: 16px 20px; border: 1px solid var(--border);
    background: var(--card); margin-bottom: 10px;
  }}
  .bubble.user {{ background: var(--user-bg); border-color: var(--user-bdr); }}
  .role {{
    font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: .04em;
    color: var(--accent); margin-bottom: 8px; display: flex; justify-content: space-between;
  }}
  .role .ts {{ font-weight: 400; color: var(--muted); }}
  .md h1, .md h2, .md h3, .md h4 {{ margin: 14px 0 8px; line-height: 1.35; }}
  .md h2 {{ font-size: 17px; }} .md h3 {{ font-size: 15.5px; }}
  .md p {{ margin: 8px 0; }}
  .md ul, .md ol {{ padding-left: 22px; margin: 8px 0; }}
  .md li {{ margin: 4px 0; }}
  .md blockquote {{
    margin: 10px 0; padding: 8px 14px; border-left: 4px solid var(--accent);
    background: rgba(59,130,246,0.06); border-radius: 0 8px 8px 0;
  }}
  .md pre {{
    background: var(--code-bg); color: var(--code-fg); padding: 12px 14px;
    border-radius: 8px; overflow-x: auto; font-size: 13px; line-height: 1.5;
  }}
  .md code {{
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    background: var(--inline-code-bg); color: var(--inline-code-fg);
    padding: 1px 5px; border-radius: 4px; font-size: 0.9em;
  }}
  .md pre code {{ background: none; color: inherit; padding: 0; }}
  .md table {{ width: 100%; border-collapse: collapse; margin: 10px 0; font-size: 13.5px; }}
  .md th, .md td {{ border: 1px solid var(--border); padding: 7px 10px; text-align: left; }}
  .md th {{ background: rgba(148,163,184,0.12); font-weight: 600; }}
  .md a {{ color: var(--accent); word-break: break-all; }}
  .img-grid {{ display: flex; flex-wrap: wrap; gap: 10px; margin-top: 10px; }}
  .img-grid img {{ max-width: 100%; max-height: 360px; border-radius: 8px; border: 1px solid var(--border); }}
  details {{
    background: var(--card); border: 1px dashed var(--border); border-radius: 10px;
    padding: 8px 14px; margin-bottom: 10px; font-size: 13.5px;
  }}
  details summary {{ cursor: pointer; color: var(--muted); font-weight: 600; }}
  @media print {{
    body {{ background: #fff; color: #111; font-size: 12.5px; }}
    .wrap {{ max-width: 100%; padding: 0; }}
    .actions {{ display: none !important; }}
    .bubble {{ break-inside: avoid-page; box-shadow: none; }}
    header {{ border: none; border-bottom: 2px solid #1d4ed8; border-radius: 0; padding: 0 0 10px; }}
  }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1 id="doc-title"></h1>
      <div class="meta" id="doc-meta"></div>
    </div>
    <div class="actions">
      <button class="btn" onclick="toggleTheme()">Theme</button>
      <button class="btn" onclick="window.print()">Print / Save PDF</button>
    </div>
  </header>
  <main id="content"></main>
</div>
<script>
const DATA = {data_json};
function esc(s) {{ return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;"); }}
function inlineMd(s) {{
  let x = esc(s);
  x = x.replace(/`([^`]+)`/g, "<code>$1</code>");
  x = x.replace(/\\*\\*([^*]+)\\*\\*/g, "<strong>$1</strong>");
  x = x.replace(/\\*([^*]+)\\*/g, "<em>$1</em>");
  x = x.replace(/\\[([^\\]]+)\\]\\((https?:\\/\\/[^\\)]+)\\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  return x;
}}
function renderMd(md) {{
  if (!md) return "";
  const blocks = [];
  let text = md.replace(/```([\\w-]*)\\n([\\s\\S]*?)```/g, (_, lang, code) => {{
    const idx = blocks.length;
    blocks.push('<pre><code>' + esc(code.trimEnd()) + '</code></pre>');
    return '\\n@@CODE_' + idx + '@@\\n';
  }});
  const lines = text.split(/\\r?\\n/);
  let out = [], inUl = false, inOl = false, i = 0;
  const closeLists = () => {{
    if (inUl) {{ out.push("</ul>"); inUl = false; }}
    if (inOl) {{ out.push("</ol>"); inOl = false; }}
  }};
  while (i < lines.length) {{
    const line = lines[i];
    const mCode = line.trim().match(/^@@CODE_(\\d+)@@$/);
    if (mCode) {{ closeLists(); out.push(blocks[Number(mCode[1])]); i++; continue; }}
    if (!line.trim()) {{ closeLists(); i++; continue; }}
    if (/^---+$/.test(line.trim())) {{ closeLists(); out.push("<hr/>"); i++; continue; }}
    // Table detection
    if (line.includes("|") && i + 1 < lines.length && /^\\s*\\|?[\\s:-]+\\|[\\s|:-]+$/.test(lines[i+1])) {{
      closeLists();
      const parseRow = r => r.trim().replace(/^\\||\\|$/g, "").split("|").map(c => c.trim());
      const headers = parseRow(line);
      let tbl = "<table><thead><tr>" + headers.map(h => "<th>" + inlineMd(h) + "</th>").join("") + "</tr></thead><tbody>";
      i += 2;
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {{
        const cols = parseRow(lines[i]);
        tbl += "<tr>" + cols.map(c => "<td>" + inlineMd(c) + "</td>").join("") + "</tr>";
        i++;
      }}
      tbl += "</tbody></table>";
      out.push(tbl);
      continue;
    }}
    const mh = line.match(/^(#{{1,4}})\\s+(.*)$/);
    if (mh) {{ closeLists(); const lvl = mh[1].length; out.push(`<h${{lvl}}>${{inlineMd(mh[2])}}</h${{lvl}}>`); i++; continue; }}
    if (line.startsWith(">")) {{ closeLists(); out.push("<blockquote>" + inlineMd(line.replace(/^>+\\s?/, "")) + "</blockquote>"); i++; continue; }}
    const mul = line.match(/^\\s*[-*+]\\s+(.*)$/);
    if (mul) {{ if (inOl) {{ out.push("</ol>"); inOl = false; }} if (!inUl) {{ out.push("<ul>"); inUl = true; }} out.push("<li>" + inlineMd(mul[1]) + "</li>"); i++; continue; }}
    const mol = line.match(/^\\s*\\d+\\.\\s+(.*)$/);
    if (mol) {{ if (inUl) {{ out.push("</ul>"); inUl = false; }} if (!inOl) {{ out.push("<ol>"); inOl = true; }} out.push("<li>" + inlineMd(mol[1]) + "</li>"); i++; continue; }}
    closeLists();
    out.push("<p>" + inlineMd(line) + "</p>");
    i++;
  }}
  closeLists();
  return out.join("\\n");
}}
function toggleTheme() {{
  const cur = document.documentElement.getAttribute("data-theme");
  document.documentElement.setAttribute("data-theme", cur === "dark" ? "light" : "dark");
}}
document.getElementById("doc-title").textContent = DATA.title;
document.getElementById("doc-meta").textContent = "Exported locally with Antigravity Clipper (0 tokens) · " + DATA.exported_at + " · " + DATA.turns.length + " selected turn(s)";
const root = document.getElementById("content");
DATA.turns.forEach((t, idx) => {{
  const wrap = document.createElement("section");
  wrap.className = "turn";
  if (t.user || (t.images && t.images.length)) {{
    const div = document.createElement("div");
    div.className = "bubble user";
    let imgsHtml = "";
    if (t.images && t.images.length) {{
      imgsHtml = '<div class="img-grid">' + t.images.map(im => `<img src="${{im.src}}" alt="${{esc(im.name)}}"/>`).join("") + '</div>';
    }}
    div.innerHTML = `<div class="role"><span>User · #${{idx + 1}}</span><span class="ts">${{esc(t.timestamp || "")}}</span></div><div class="md">${{renderMd(t.user)}}</div>${{imgsHtml}}`;
    wrap.appendChild(div);
  }}
  if (t.thinking) {{
    const det = document.createElement("details");
    det.innerHTML = `<summary>Thinking Process</summary><div class="md">${{renderMd(t.thinking)}}</div>`;
    wrap.appendChild(det);
  }}
  if (t.tools && t.tools.length) {{
    const det = document.createElement("details");
    det.innerHTML = `<summary>Tool Calls (${{t.tools.length}})</summary><ul>` + t.tools.map(tc => `<li><code>${{esc(tc.name)}}</code>${{tc.summary ? ": " + esc(tc.summary) : ""}}</li>`).join("") + "</ul>";
    wrap.appendChild(det);
  }}
  if (t.assistant) {{
    const div = document.createElement("div");
    div.className = "bubble";
    div.innerHTML = `<div class="role"><span>Assistant</span></div><div class="md">${{renderMd(t.assistant)}}</div>`;
    wrap.appendChild(div);
  }}
  root.appendChild(wrap);
}});
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Local HTTP Server (127.0.0.1 only)
# ---------------------------------------------------------------------------
class ClipperHandler(BaseHTTPRequestHandler):
    brain_roots: list[str] = []

    def log_message(self, format, *args):
        pass  # Keep console clean

    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, body: bytes, content_type: str, filename: str | None = None, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if filename:
            quoted = urllib.parse.quote(filename)
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quoted}")
        self.end_headers()
        self.wfile.write(body)

    def _resolve_conv_dir(self, conv_id: str) -> str | None:
        # Strict single-segment ID check to prevent path traversal
        if not conv_id or "/" in conv_id or "\\" in conv_id or ".." in conv_id:
            return None
        for root in self.brain_roots:
            cand = os.path.join(root, conv_id)
            if os.path.isdir(cand) and find_transcript_file(cand):
                return cand
        return None

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path in ("/", "/index.html"):
            idx_path = os.path.join(APP_DIR, "index.html")
            with open(idx_path, "rb") as f:
                self._send_bytes(f.read(), "text/html; charset=utf-8")
            return

        if path == "/api/conversations":
            convs = list_conversations(self.brain_roots)
            self._send_json({"roots": self.brain_roots, "conversations": convs})
            return

        m_conv = re.match(r"^/api/conversation/([^/]+)$", path)
        if m_conv:
            cid = urllib.parse.unquote(m_conv.group(1))
            cdir = self._resolve_conv_dir(cid)
            if not cdir:
                self._send_json({"error": "Conversation not found"}, status=404)
                return
            try:
                data = parse_conversation_turns(cdir)
                self._send_json(data)
            except Exception as e:
                self._send_json({"error": str(e)}, status=500)
            return

        if path == "/api/media":
            qs = urllib.parse.parse_qs(parsed.query)
            cid = (qs.get("conv") or [""])[0]
            name = (qs.get("name") or [""])[0]
            cdir = self._resolve_conv_dir(cid)
            if not cdir or not name or "/" in name or "\\" in name or ".." in name:
                self.send_error(404)
                return
            img_path = os.path.join(cdir, ".user_uploaded", name)
            if not os.path.isfile(img_path):
                self.send_error(404)
                return
            mime = mimetypes.guess_type(img_path)[0] or "application/octet-stream"
            with open(img_path, "rb") as f:
                self._send_bytes(f.read(), mime)
            return

        self.send_error(404)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/api/export":
            self.send_error(404)
            return

        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json({"error": "Invalid JSON"}, status=400)
            return

        cid = body.get("conversation_id") or ""
        cdir = self._resolve_conv_dir(cid)
        if not cdir:
            self._send_json({"error": "Conversation not found"}, status=404)
            return

        selected = set(int(x) for x in (body.get("selected_indices") or []))
        if not selected:
            self._send_json({"error": "No turns selected"}, status=400)
            return

        fmt = (body.get("format") or "markdown").lower()
        opts = body.get("options") or {}
        conv = parse_conversation_turns(cdir)

        safe_title = re.sub(r'[\\/:*?"<>|]+', "_", (opts.get("custom_title") or conv["title"])[:48]).strip() or cid[:8]

        if fmt == "markdown":
            md = export_markdown(conv, selected, opts)
            if body.get("preview"):
                self._send_json({"content": md, "filename": f"{safe_title}.md"})
            else:
                self._send_bytes(md.encode("utf-8"), "text/markdown; charset=utf-8", f"{safe_title}.md")
            return

        if fmt == "html":
            doc_html = export_html(conv, selected, opts)
            if body.get("preview"):
                self._send_json({"content": doc_html, "filename": f"{safe_title}.html"})
            else:
                self._send_bytes(doc_html.encode("utf-8"), "text/html; charset=utf-8", f"{safe_title}.html")
            return

        self._send_json({"error": f"Unsupported format: {fmt}"}, status=400)


def main():
    parser = argparse.ArgumentParser(description="Antigravity Clipper — Zero-token selective conversation exporter")
    parser.add_argument("--port", type=int, default=0, help="Port to bind on 127.0.0.1 (0 = auto free port)")
    parser.add_argument("--dir", action="append", default=[], help="Extra Antigravity brain directory to scan")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    args = parser.parse_args()

    roots = get_brain_roots(args.dir)
    ClipperHandler.brain_roots = roots

    server = ThreadingHTTPServer(("127.0.0.1", args.port), ClipperHandler)
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"

    print("==========================================================")
    print("  Antigravity Clipper (100% Local · Zero Token)")
    print(f"  URL   : {url}")
    print(f"  Roots : {', '.join(roots) if roots else '(none found)'}")
    print("  Press Ctrl+C to stop.")
    print("==========================================================")

    if not args.no_browser:
        webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.server_close()


if __name__ == "__main__":
    main()
