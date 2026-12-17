"""Expand selected timeline intervals into bounded H3 continuation passes."""
import copy
import math
from .h3_context_media import reference_context_media
from .h3_timing import plan_h3_clips, timing_from_filename


def expand_keyframe_runs(data, max_segment_seconds=15):
    """Replace selected intervals and long video-reference clips with generation passes in place.

    A whole clip continuing a split predecessor uses the part that reaches the
    predecessor's end. Return whether the resulting run contains keyframe segments.
    """
    requests = {str(run["clip_id"]): run for run in (data.get("h3_generation") or {}).get("keyframe_runs", [])}
    materials = {str(row["id"]): row for row in data.get("materials", [])}
    expanded = []
    final_parts = {}
    source_clips = {str(row.get("source_clip_id") or row["id"]): row
                    for row in data.get("composition_clips", []) + data["clips"]}
    for clip in data["clips"]:
        parent = str(clip.get("source_clip_id") or clip["id"])
        fps = float(data["fps"])
        start_ms = clip.get("preview_start_ms", clip["start_ms"])
        end_ms = clip.get("preview_end_ms", clip["end_ms"])
        duration_frames = round((end_ms - start_ms) * fps / 1000)
        request = requests.get(parent)
        if request is None and (max_segment_seconds is None or clip.get("clip_role") != "video_ref" or duration_frames <= max_segment_seconds * fps):
            expanded.append(clip)
            continue
        explicit = request is not None
        request = request or {"fps": fps, "clip_start_ms": start_ms,
                              "intervals": [{"start_frame": 0, "end_frame": duration_frames, "prompt": ""}]}
        if abs(float(request["fps"]) - fps) > 1e-6:
            raise ValueError("Keyframe run frame rate changed. Confirm the intervals again.")
        origin = int(request["clip_start_ms"])
        intervals = request["intervals"]
        previous_end = -1
        for interval_index, interval in enumerate(intervals):
            interval_number = int(interval.get("number", interval_index + 1))
            first, last = int(interval["start_frame"]), int(interval["end_frame"])
            if first < 0 or last <= first or first < previous_end:
                raise ValueError("Keyframe intervals must be ordered, non-overlapping frame ranges.")
            previous_end = last
            local_start = origin + round(first * 1000 / fps)
            local_end = origin + round(last * 1000 / fps)
            if local_start < start_ms - 1 or local_end > end_ms + 1:
                raise ValueError("Keyframe interval is outside the Clip. Confirm the intervals again.")
            count = 1 if max_segment_seconds is None else math.ceil((last - first) / max(1, math.floor(max_segment_seconds * fps)))
            keyframe_prompt = interval.get("prompt") or ""
            prompt = keyframe_prompt if keyframe_prompt.strip() or not interval.get("use_clip_prompt", True) else clip.get("prompt", "")
            generation = interval.get("generation") or {}
            reference_previous = bool(generation.get("referencePrevious")) if explicit else bool(clip.get("reference_previous"))
            previous_parent = interval.get("previous_clip_id", parent) if explicit else (clip.get("h3_timing") or {}).get("previous_source_clip_id")
            previous_row = next((r for r in reversed(expanded) if
                ((r.get("keyframe_segment") or {}).get("clip_id") == previous_parent and
                 (not explicit or (r.get("keyframe_segment") or {}).get("end_frame") == interval.get("previous_end_frame", first))) or
                (not r.get("keyframe_segment") and str(r.get("source_clip_id") or r["id"]) == previous_parent)), None) if reference_previous else None
            previous_video = (interval.get("previous_output_video", "") if explicit else clip.get("previous_output_video", "")) if reference_previous else ""
            previous_media = clip.get("previous_reference_media", {}) if reference_previous and not explicit else {}
            if reference_previous:
                source = source_clips.get(str(previous_parent))
                source_end_frame = interval.get("previous_end_frame", first) if explicit else (
                    round((source["end_ms"] - source["start_ms"]) * fps / 1000) if source else 0)
                if source and source_end_frame > 0:
                    previous_media = reference_context_media(source, materials, round(source_end_frame * 1000 / fps))
            if reference_previous and previous_row is None and not previous_video and not (previous_media.get("videos") or previous_media.get("audios")):
                reference_previous = False
            previous_id = str(previous_row.get("source_clip_id") or previous_row["id"]) if previous_row else (f"{parent}__previous_{first}" if reference_previous else None)
            if previous_row:
                previous_row["save_latent"] = True
                if not previous_row.get("h3_timing"):
                    previous_row.setdefault("preview_start_ms", previous_row["start_ms"])
                    previous_row.setdefault("preview_end_ms", previous_row["end_ms"])
                    plan_h3_clips([previous_row], fps)
                previous_row["h3_timing"]["save_latent"] = True
            carry = previous_row["h3_timing"]["tail_frames"] if previous_row else (
                int((clip.get("h3_timing") or {}).get("context_carry_frames", 0)) if previous_video and not explicit else 0)
            if explicit and previous_video and previous_row is None:
                saved_timing = timing_from_filename(previous_video)
                if saved_timing:
                    carry = round(saved_timing["tail_frames"] * fps / saved_timing["fps"])
            for part in range(count):
                begin = first + round((last - first) * part / count)
                end = first + round((last - first) * (part + 1) / count)
                row = copy.deepcopy(clip)
                cid = f"{parent}__kf{interval_number}_{part + 1}"
                row.update(id=cid, source_clip_id=cid, start_ms=origin + round(begin * 1000 / fps),
                           end_ms=origin + round(end * 1000 / fps), save_latent=part + 1 < count or bool(generation.get("saveLatent") if explicit else clip.get("save_latent")),
                           save_latent_manual=bool(generation.get("saveLatent") if explicit else clip.get("save_latent_manual", clip.get("save_latent"))))
                row["preview_start_ms"], row["preview_end_ms"] = row["start_ms"], row["end_ms"]
                row.pop("playback_spans", None)
                row.pop("previous_output_video", None)
                row.pop("previous_reference_media", None)
                if explicit:
                    row.pop("previous_reference_video", None)
                    row.update(auto_prompt=bool(generation.get("autoPrompt")),
                               use_audio_track_audio=bool(generation.get("useAudioTrackAudio")),
                               seed=generation.get("seed", -1), reference_previous=reference_previous)
                if not part and previous_video:
                    row["previous_output_video"] = previous_video
                if not part and previous_media:
                    row["previous_reference_media"] = previous_media
                context = 22 if previous_id else 0
                row["h3_motion_context_length"] = context
                frames = end - begin
                raw = max(5, frames + context - carry)
                raw += (5 - raw) % 17
                row["h3_timing"] = dict(version=2, fps=fps, context_frames=context, context_carry_frames=carry, raw_frames=raw,
                    head_frames=0, tail_frames=raw - context + carry - frames, play_frames=frames,
                    save_latent=row["save_latent"], previous_source_clip_id=previous_id)
                stem, extension = clip["output_video"].rsplit(".", 1)
                if stem.endswith("_kf0"):
                    stem = stem[:-4]
                number = interval_number if explicit else 0
                suffix = f"_part{part + 1}" if count > 1 else ""
                row["output_video"] = f"{stem}_kf{number}{suffix}.{extension}"
                row["prompt"] = prompt
                inputs = row.pop("keyframe_inputs", None)
                if inputs:
                    row.update(inputs[interval_index])
                row.pop("h3_generated_prompt", None)
                row["keyframe_segment"] = dict(clip_id=parent, start_frame=begin, end_frame=end, fps=fps,
                    interval_start_frame=first, interval=interval_number, part=part + 1, parts=count, prompt=prompt)
                offset_start = row["start_ms"] - start_ms
                offset_end = row["end_ms"] - start_ms
                row["audios"] = []
                audios = clip.get("audios", [])
                if explicit and "keyframe_track_audios" in clip:
                    refs = inputs[interval_index]["audios"] if inputs else clip.get("keyframe_reference_audios", [])
                    audios = refs + (clip["keyframe_track_audios"] if generation.get("useAudioTrackAudio") else [])
                row.pop("keyframe_track_audios", None)
                row.pop("keyframe_reference_audios", None)
                for audio in audios:
                    source_start = int(audio.get("source_start_ms", 0))
                    audio_start = int(audio.get("clip_offset_ms", 0))
                    audio_rate = float(audio.get("playback_rate", 1))
                    audio_end = audio_start + round((int(audio["source_end_ms"]) - source_start) / audio_rate)
                    left, right = max(offset_start, audio_start), min(offset_end, audio_end)
                    if right > left:
                        sliced = dict(audio, source_start_ms=source_start + round((left - audio_start) * audio_rate),
                                      source_end_ms=source_start + round((right - audio_start) * audio_rate), clip_offset_ms=left - offset_start,
                                      host_local_start_ms=int(audio.get("host_local_start_ms", 0)) + left - audio_start)
                        row["audios"].append(sliced)
                reference = request.get("reference")
                for ref in row.get("images", []):
                    material = materials.get(str(ref.get("id")))
                    if material and not ref.get("prompt_only") and (material.get("reference_timeline") or material.get("kind") == "video") and (
                            not reference or str(ref.get("id")) != str(reference["id"])):
                        sliced = copy.deepcopy(material)
                        sliced["id"] = f"{material['id']}__{cid}"
                        trim = material.get("video_trim") or {}
                        rate = float(trim.get("rate", 1))
                        sliced["video_trim"] = dict(trim, file=trim.get("file") or material["file"],
                            start=float(trim.get("start", 0)) + begin / fps * rate,
                            duration=frames / fps * rate, rate=rate)
                        data["materials"].append(sliced)
                        ref["id"] = sliced["id"]
                if reference and any(str(ref["id"]) == str(reference["id"]) for ref in row.get("images", [])):
                    material = copy.deepcopy(materials[str(reference["id"])])
                    source = material.get("video_trim") or {}
                    material_id = f"{material['id']}__{cid}"
                    rate = float(reference["rate"])
                    material.update(id=material_id, video_trim=dict(file=source.get("file") or material["file"],
                        start=float(reference["start"]) + begin / fps * rate, duration=frames / fps * rate, rate=rate))
                    data["materials"].append(material)
                    row["images"] = [dict(ref, id=material_id, prompt_only=False) if str(ref.get("id")) == str(reference["id"]) else ref
                                     for ref in row.get("images", [])]
                expanded.append(row)
                if abs(row["end_ms"] - end_ms) <= 1:
                    final_parts[parent] = row
                previous_id = cid
                carry = row["h3_timing"]["tail_frames"]
    if not expanded:
        raise ValueError("Select at least one keyframe interval to run.")
    # A whole Clip following a split Clip continues from the actual last part.
    for index, row in enumerate(expanded):
        prior = final_parts.get((row.get("h3_timing") or {}).get("previous_source_clip_id"))
        if prior is None or row.get("keyframe_segment") or not row.get("reference_previous"):
            continue
        prior["save_latent"] = prior["h3_timing"]["save_latent"] = True
        chain = [row]
        for following in expanded[index + 1:]:
            owner = (following.get("h3_timing") or {}).get("previous_source_clip_id")
            if not following.get("keyframe_segment") and owner == str(chain[-1].get("source_clip_id") or chain[-1]["id"]):
                chain.append(following)
        for item in chain:
            item.setdefault("source_clip_id", str(item["id"]))
            item.setdefault("preview_start_ms", item["start_ms"])
            item.setdefault("preview_end_ms", item["end_ms"])
        plan_h3_clips(chain, fps, previous_clip=prior)
    data["clips"] = expanded
    return any(row.get("keyframe_segment") for row in expanded)
