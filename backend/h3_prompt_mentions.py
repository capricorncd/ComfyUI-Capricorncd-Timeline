"""Resolve editor asset names against a clip's ordered references."""
import re
from pathlib import Path
from .prompt_text import strip_comment_lines


def asset_name(row):
    return str(row.get('name') or str(row.get('file') or '').replace('\\', '/').rsplit('/', 1)[-1]).strip()


def _mention_pattern(names):
    choices = '|'.join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    return re.compile(r'(?<![A-Za-z0-9_@])@(' + choices + r')(?![\w])')


_SUBJECT_LINE = re.compile(r'^\s*(?:subject_definitions\s*[:：]\s*)?(?:[-*•]\s*)?<Subject\s+\d+>\s*(?:[:：]|来自|from\b|@)', re.I)
# A closing </d> before the next <d> marks H3 dialogue.
_DESCRIPTION = re.compile(r'<d>(?!(?:(?!<d>).)*</d>)', re.I | re.S)
_NEXT_MENTION = re.compile(r'(?<![A-Za-z0-9_@])@(?=\S)')
_FRAME_MARKER = re.compile(r'<(ff|ef)>[^\S\r\n]*(?=@)', re.I)
_VIDEO_MARKER = re.compile(r'<(sv|rv)>[^\S\r\n]*(?=@)', re.I)


def _mention_aliases(references):
    aliases = {}
    for row, tag in references:
        for name in [asset_name(row), *(row.get("prompt_aliases") or [])]:
            if name:
                aliases.setdefault(name, set()).add(tag)
    return aliases


def _marked_mentions(clip, prepend, append, marker_pattern, references, kind):
    includes = clip.get("prompt_includes")
    parts = [prepend if clip.get("use_prepend_prompt", True) else "",
             clip.get("prompt") if not isinstance(includes, list) or "clip" in includes else "",
             append if clip.get("use_append_prompt", True) else ""]
    text = strip_comment_lines("\n".join(part for part in parts if part))
    if not marker_pattern.search(text):
        return {}
    names = _mention_aliases(references)
    pattern = _mention_pattern(names)
    slots = {}
    for marker in marker_pattern.finditer(text):
        side = marker[1].lower()
        mention = pattern.match(text, marker.end())
        if not mention or mention[1] not in names:
            raise ValueError(f"<{side}> must precede an enabled @{kind} in this Clip.")
        ids = names[mention[1]]
        if len(ids) != 1:
            raise ValueError(f"Ambiguous {kind} @{mention[1]}. Give the assets different names.")
        key = next(iter(ids))
        if side in slots and slots[side] != key:
            raise ValueError(f"Only one {kind} can be assigned to <{side}>.")
        slots[side] = key
    return slots


def resolve_frame_mentions(clip, materials, prepend="", append=""):
    """Bind the active Clip or keyframe prompt without changing the saved project.

    Explicit frame markers replace positional binding. In particular <ef>@End
    alone must never pin an unmarked character reference as the first frame.
    """
    def images():
        for ref in clip.get("images") or []:
            mid = ref.get("id") if isinstance(ref, dict) else ref
            row = materials.get(mid, ref)
            if mid and isinstance(row, dict) and row.get("kind", "image") == "image":
                yield row, mid

    frames = _marked_mentions(clip, prepend, append, _FRAME_MARKER, images(), "image")
    if not frames:
        return clip
    # A loop can pin the same image at both ends while loading it only once.
    anchors = list(dict.fromkeys(frames[side] for side in ("ff", "ef") if side in frames))
    return dict(clip, clip_role="first_last", anchor_image_ids=anchors,
                first_frame_media_id=frames.get("ff", ""), last_frame_media_id=frames.get("ef", ""))


def strip_frame_markers(prompt):
    return _FRAME_MARKER.sub("", prompt)


def resolve_video_mentions(clip, videos, prepend="", append=""):
    references = ((row, i) for i, row in enumerate(videos))
    return _marked_mentions(clip, prepend, append, _VIDEO_MARKER, references, "video")


def strip_video_markers(prompt):
    return _VIDEO_MARKER.sub("", prompt)


def append_subject_descriptions(prompt, rows, *, automatic, description_for):
    """Expand explicit markers on any line. Only Subject images get automatic descriptions."""
    # Find markers before splitting at mentions or line breaks inside dialogue.
    markers = [match.start() for match in _DESCRIPTION.finditer(prompt)]
    if not automatic and not markers:
        return prompt
    assets = {}
    for row in rows:
        name = asset_name(row)
        if name:
            # Ambiguous names are reported by compile_h3_mentions. Never choose a description for them.
            assets[name] = row if name not in assets else None
    if not assets:
        return prompt
    pattern = _mention_pattern(assets)
    descriptions = {}
    lines = prompt.split('\n')
    offset = 0
    for index, line in enumerate(lines):
        start = offset
        offset += len(line) + 1
        auto_line = automatic and _SUBJECT_LINE.match(line)
        if not auto_line and '<d>' not in line.lower():
            continue
        parts = []
        cursor = 0
        for match in pattern.finditer(line):
            row = assets[match[1]]
            if not row:
                continue
            # Even an unresolved @name starts a new segment. Its marker must not
            # silently pick up the preceding asset's description.
            following = _NEXT_MENTION.search(line, match.end())
            stop = following.start() if following else len(line)
            tail = line[match.end():stop]
            explicit = [pos - start - match.end() for pos in markers if start + match.end() <= pos < start + stop]
            if not explicit and (not auto_line or row.get('kind', 'image') != 'image' or row.get('use_prompt') is False):
                continue
            if match[1] not in descriptions:
                text = strip_comment_lines(description_for(row))
                descriptions[match[1]] = ' '.join(part.strip() for part in text.split('\n') if part.strip())
            description = descriptions[match[1]]
            if explicit:
                expanded = tail
                for pos in reversed(explicit):
                    expanded = expanded[:pos] + description + expanded[pos + 3:]
                if re.match(r'\w', expanded):
                    expanded = ' ' + expanded
            elif description and description not in tail:
                expanded = tail.rstrip() + ' ' + description + (' ' if following else '')
            else:
                continue
            parts.extend((line[cursor:match.end()], expanded))
            cursor = stop
        lines[index] = ''.join(parts) + line[cursor:]
    return '\n'.join(lines)


def compile_bernini_mentions(prompt, rows):
    images = (row for row in rows if isinstance(row, dict) and row.get('kind', 'image') == 'image')
    return compile_h3_mentions(prompt, ((row, f'image{i}') for i, row in enumerate(images)))


def compile_h3_mentions(prompt, references):
    prompt = strip_comment_lines(prompt)
    aliases = _mention_aliases(references)
    if not aliases or '@' not in prompt:
        return prompt
    pattern = _mention_pattern(aliases)
    def replace(match):
        tags = aliases[match[1]]
        if len(tags) != 1:
            raise ValueError(f'Ambiguous asset name @{match[1]}. Give the referenced assets different names.')
        tag = next(iter(tags))
        if tag is None:
            raise ValueError(f'Reference @{match[1]} was not loaded for MiniMax H3. Check the file and reference limits.')
        return tag
    return pattern.sub(replace, prompt)


def refmod_reference_rows(rows, prompt):
    clean = strip_comment_lines(prompt)
    result = []
    for row in rows:
        name = str(row.get('path') or '')
        pattern = r'(?<![A-Za-z0-9_@])@' + re.escape(name) + r'(?![\w])'
        if name and re.search(pattern, prompt) and not re.search(pattern, clean):
            continue
        result.append(row)
    return result


def prompt_reference_rows(project, clip, *, prompt=None):
    """Resolve active @names from text. Saved IDs can outlive a deleted or commented mention."""
    settings = project.get('settings') or {}
    if prompt is None:
        prompt = clip.get('prompt') or ''
        for run in (settings.get('h3_generation') or {}).get('keyframe_runs', []):
            if str(run.get('clip_id')) == str(clip.get('id')):
                prompt = '\n'.join((part.get('prompt') or '').strip() or prompt for part in run['intervals'])
                break
    texts = [prompt]
    for key in ('prepend_prompt', 'append_prompt'):
        if clip.get('use_' + key, True):
            texts.append(settings.get(key) or '')
    text = strip_comment_lines('\n'.join(texts))
    if '@' not in text:
        return []
    catalog = [row for row in project.get('media', []) if row.get('id') and '@' + asset_name(row) in text]
    names = {asset_name(row) for row in catalog if asset_name(row)}
    if not names:
        return []
    mentioned = {match[1] for match in _mention_pattern(names).finditer(text)}
    disabled = {mid for mid, enabled in zip(clip.get('media_ids') or [], clip.get('media_enabled') or [])
                if enabled is False}
    return [row for row in catalog if row['id'] not in disabled and asset_name(row) in mentioned]


def h3_prompt_skill(payload):
    selected = str(payload.get('skill') or '')
    if str(payload.get('agent') or 'MiniMaxH3') != 'MiniMaxH3':
        return selected
    rules = Path(__file__).with_name('h3_reference_skill.md').read_text(encoding='utf-8')
    return '\n\n'.join(part for part in (rules, selected) if part)
