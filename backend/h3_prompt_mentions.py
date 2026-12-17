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
# A closing </d> before the next <d> marks H3 dialogue, not an image placeholder.
_DESCRIPTION = re.compile(r'<d>(?!(?:(?!<d>).)*</d>)', re.I)
_NEXT_MENTION = re.compile(r'(?<![A-Za-z0-9_@])@(?=\S)')
_FRAME_MARKER = re.compile(r'<(ff|ef)>[ \t]*(?=@)', re.I)


def resolve_frame_mentions(clip, materials, prepend="", append=""):
    """Bind the active Clip or keyframe prompt without changing the saved project.

    Explicit frame markers replace positional binding. In particular <ef>@End
    alone must never pin an unmarked character reference as the first frame.
    """
    parts = [prepend if clip.get("use_prepend_prompt", True) else "",
             clip.get("prompt"), append if clip.get("use_append_prompt", True) else ""]
    text = strip_comment_lines("\n".join(part for part in parts if part))
    if not _FRAME_MARKER.search(text):
        return clip
    names = {}
    for ref in clip.get("images") or []:
        mid = ref.get("id") if isinstance(ref, dict) else ref
        row = materials.get(mid, ref)
        if not isinstance(row, dict) or row.get("kind", "image") != "image" or not mid:
            continue
        name = asset_name(row)
        if name:
            names.setdefault(name, set()).add(mid)
    pattern = _mention_pattern(names)
    frames = {}
    for marker in _FRAME_MARKER.finditer(text):
        side = marker[1].lower()
        mention = pattern.match(text, marker.end())
        if not mention or mention[1] not in names:
            raise ValueError(f"<{side}> must precede an @image in this Clip.")
        ids = names[mention[1]]
        if len(ids) != 1:
            raise ValueError(f"Ambiguous frame image @{mention[1]}. Give the images different names.")
        mid = next(iter(ids))
        if side in frames and frames[side] != mid:
            raise ValueError(f"Only one image can be assigned to <{side}>.")
        frames[side] = mid
    # A loop can pin the same image at both ends while loading it only once.
    anchors = list(dict.fromkeys(frames[side] for side in ("ff", "ef") if side in frames))
    return dict(clip, clip_role="first_last", anchor_image_ids=anchors,
                first_frame_media_id=frames.get("ff", ""), last_frame_media_id=frames.get("ef", ""))


def strip_frame_markers(prompt):
    return _FRAME_MARKER.sub("", prompt)


def append_subject_descriptions(prompt, rows, *, automatic, description_for):
    """Expand each image's own Subject segment before H3 replaces its @name."""
    if not automatic and not _DESCRIPTION.search(prompt):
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
    for index, line in enumerate(lines):
        if not _SUBJECT_LINE.match(line):
            continue
        parts = []
        cursor = 0
        for match in pattern.finditer(line):
            row = assets[match[1]]
            if not row or row.get('kind', 'image') != 'image':
                continue
            # Even an unresolved @name starts a new segment. Its marker must not
            # silently pick up the preceding image's description.
            following = _NEXT_MENTION.search(line, match.end())
            stop = following.start() if following else len(line)
            tail = line[match.end():stop]
            explicit = _DESCRIPTION.search(tail)
            if not explicit and not automatic:
                continue
            if match[1] not in descriptions:
                text = strip_comment_lines(description_for(row))
                descriptions[match[1]] = ' '.join(part.strip() for part in text.split('\n') if part.strip())
            description = descriptions[match[1]]
            if explicit:
                expanded = _DESCRIPTION.sub(lambda _: description, tail)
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
    aliases = {}
    for row, tag in references:
        for name in [asset_name(row), *(row.get('prompt_aliases') or [])]:
            if name:
                aliases.setdefault(name, set()).add(tag)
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


def prompt_reference_rows(project, clip):
    catalog = [row for row in project.get('media', []) if isinstance(row, dict)]
    selected = set(clip.get('prompt_media_ids') or [])
    texts = [clip.get('prompt', '')]
    settings = project.get('settings') or {}
    for run in (settings.get('h3_generation') or {}).get('keyframe_runs', []):
        if str(run.get('clip_id')) == str(clip.get('id')):
            texts.extend(interval.get('prompt', '') for interval in run.get('intervals', []))
    for key in ('prepend_prompt', 'append_prompt'):
        if clip.get('use_' + key, True):
            texts.append(settings.get(key, ''))
    for row in catalog:
        if row.get('id') in (clip.get('media_ids') or []):
            texts.extend(point.get('description', '') for point in (row.get('video_shots') or {}).get('points', []))
    raw_text = '\n'.join(str(value or '') for value in texts)
    text = strip_comment_lines(raw_text)
    result = []
    for row in catalog:
        name = asset_name(row)
        pattern = r'(?<![A-Za-z0-9_@])@' + re.escape(name) + r'(?![\w])'
        mentioned = bool(name and re.search(pattern, text))
        comment_only = bool(name and re.search(pattern, raw_text) and not mentioned)
        if mentioned or (row.get('id') in selected and not comment_only):
            result.append(row)
    return result


def h3_prompt_skill(payload):
    selected = str(payload.get('skill') or '')
    if str(payload.get('agent') or 'MiniMaxH3') != 'MiniMaxH3':
        return selected
    rules = Path(__file__).with_name('h3_reference_skill.md').read_text(encoding='utf-8')
    return '\n\n'.join(part for part in (rules, selected) if part)
