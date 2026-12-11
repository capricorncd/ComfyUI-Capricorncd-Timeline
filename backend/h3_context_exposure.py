"""Match the exposure of a redrawn H3 motion context to its source frames."""
from collections import deque
import logging
import math

import av
import torch


LUMA = (0.2126, 0.7152, 0.0722)


def _tail_luma(path, count, fps):
    with av.open(path) as container:
        if not container.streams.video:
            return None
        stream = container.streams.video[0]
        rate = float(stream.average_rate or fps)
        needed = max(1, round(count * rate / fps))
        tail = deque(maxlen=needed)
        start = stream.start_time or 0
        if stream.duration is not None:
            start += max(0, stream.duration - math.ceil((needed + 1) / rate / stream.time_base))
            container.seek(start, stream=stream)
        for frame in container.decode(stream):
            if frame.pts is not None and frame.pts < start:
                continue
            rgb = frame.reformat(width=32, height=32, format="rgb24", interpolation="AREA").to_ndarray()
            tail.append(float(rgb.mean(axis=(0, 1)) @ LUMA) / 255)
    if len(tail) == needed:
        return [tail[min(needed - 1, round(i * rate / fps))] for i in range(count)]
    return None


def match_context_exposure(images, previous_video, count, fps):
    """Adjust RGB gain in place before interpolation. Leave new shots and audio alone."""
    if not previous_video or not count:
        return 0
    try:
        reference = _tail_luma(previous_video, count, fps)
    except (OSError, av.FFmpegError) as exc:
        logging.getLogger(__name__).warning("H3: could not read exposure reference %s: %s", previous_video, exc)
        return 0
    if reference is None:
        return 0
    # H3 can hold the last redrawn picture for the first few new frames.
    head = images[:count + 4]
    thumbs = torch.nn.functional.adaptive_avg_pool2d(head.movedim(-1, 1), (16, 16)).float().cpu()
    actual = thumbs.mean(dim=(2, 3)) @ thumbs.new_tensor(LUMA)
    gains = torch.ones_like(actual)
    for i, target in enumerate(reference):
        if actual[i] > target + 2 / 255:
            gains[i] = target / actual[i]
    for i in range(count, len(head)):
        if gains[count - 1] == 1 or (thumbs[i] - thumbs[count - 1]).abs().mean() > 0.04:
            break
        if actual[i] <= reference[-1] + 2 / 255:
            break
        gain = max(gains[count - 1].item(), reference[-1] / actual[i].item())
        weight = min(1.0, (count + 4 - i) / 3)
        gains[i] = 1 - (1 - gain) * weight
    head.mul_(gains.to(images).view(-1, 1, 1, 1))
    return int((gains < 1).sum())
