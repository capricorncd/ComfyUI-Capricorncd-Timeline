import { showCapAlert, showCapConfirm } from "../cap_ui.js";
import '../components/Dialog.js';
import '../components/DropdownButton.js';
import '../components/FormControls.js';
import '../components/StatusMessage.js';
import '../components/PromptHistoryActions.js';
import '../components/HelpIcon.js';
import { selectedKeyframeRun } from './KeyframeRun.js';
import { iconHtml } from '../cap_icons.js';
import { makeT } from '../cap_i18n.js';
import { t as T } from '../i18n/timeline_editor.js';

export const draftT = makeT({
    en: {
        generate_selected_keyframe: "Preview sampling — selected keyframe",
        delete_all: 'Delete all', removed_all: 'Move all listed preview versions and their video, latent and metadata files to the system recycle bin? Ctrl+Z cannot restore them.',
        batch: 'Batch actions', unlink: 'Unlink (keep files)', unlink_all: 'Unlink all',
        unlink_all_previews: 'Unlink all preview samples',
        confirm_unlink_all_previews: 'Unlink {versions} preview samples from {clips} director Clips, including locked tracks? Files are kept on disk. Undo with Ctrl+Z.',
        associate: 'Associate existing previews', no_match: 'No previews matching this Clip or keyframe interval were found.', hd: 'Generate HD', segment: 'Keyframe {interval} · part {part}/{parts}', start: 'Clip start {time}',
        previous_clip: 'Previous Clip', next_clip: 'Next Clip', previous_keyframe: 'Previous keyframe', next_keyframe: 'Next keyframe', keyframe_position: 'Keyframe {index}/{total}', disable_all: 'Disable all previews', generated: 'Generated {time}', unknown_time: 'Unknown',
        playback_mode: "Preview versions", playback_hint: "Play preview versions along the timeline (latest enabled version per Clip)", playback_exit: "Exit preview version playback",
        generate_all: "Preview sampling — all clips", generate_selected: "Preview sampling — selected clips",
        title: 'Preview sampling manager', generate: 'Batch preview sampling',
        empty: 'No first-pass versions. Generate candidates to save low-resolution previews and their latents.',
        hint_label: 'Preview sampling information', hint: 'Run automatically refines the latest valid preview latent. Disabled versions remain available for preview. Deleting moves video, latent and metadata to the recycle bin and cannot be undone with Ctrl+Z.',
        enabled: 'Enabled', disabled: 'Disabled', remove: 'Remove version', close: 'Close',
        no_video: 'Preview video is unavailable.', unavailable: 'Connect H3 Video Generator to this Timeline Editor first.',
        failed: 'Could not run: {message}', prompt: 'Preview sampling prompt', delete_failed: 'Could not delete: {message}', removed: 'Move this version’s video, latent and metadata files to the system recycle bin? Ctrl+Z cannot restore them. Restore all files manually from the recycle bin, then use Associate existing previews to link the version again.',
    },
    zh: {
        generate_selected_keyframe: "选中关键帧预览采样",
        delete_all: '全部删除', removed_all: '删除当前列表的全部预览版本，并将视频、latent 和版本信息文件移入系统回收站？此操作不支持 Ctrl+Z。',
        batch: '批量操作', unlink: '解绑（保留磁盘文件）', unlink_all: '全部解绑',
        unlink_all_previews: '解绑所有预览采样',
        confirm_unlink_all_previews: '解绑 {clips} 个导演 Clip 的全部 {versions} 个预览采样？包含锁定轨道，保留磁盘文件。可按 Ctrl+Z 撤销。',
        associate: '关联已有预览', no_match: '没有找到属于当前 Clip 或关键帧区间的预览版本。', hd: '生成高清版', segment: '关键帧区间 {interval} · 第 {part}/{parts} 段', start: 'Clip 内开始 {time}',
        previous_clip: '上一个 Clip', next_clip: '下一个 Clip', previous_keyframe: '上一个关键帧', next_keyframe: '下一个关键帧', keyframe_position: '关键帧 {index}/{total}', disable_all: '全部禁用', generated: '生成时间 {time}', unknown_time: '未知',
        playback_mode: "预览版模式", playback_hint: "沿时间轴播放各 Clip 最新启用的预览版", playback_exit: "退出预览版播放模式",
        generate_all: "全部片段预览采样", generate_selected: "选中片段预览采样",
        title: '预览采样管理', generate: '批量预览采样',
        empty: '暂无预览采样。批量预览采样后，这里会保存低清预览与对应的 latent。',
        hint_label: '预览采样说明', hint: '运行时自动使用最新有效预览的 latent 进行二次采样。禁用后仍可预览；删除会将视频、latent 和版本信息移入回收站，不支持 Ctrl+Z。',
        enabled: '启用', disabled: '已禁用', remove: '删除版本', close: '关闭',
        no_video: '预览视频不可用。', unavailable: '请先将 H3 Video Generator 连接到当前时间轴编辑器。',
        failed: '运行失败：{message}', prompt: '预览采样提示词', delete_failed: '删除失败：{message}', removed: '删除此版本并将视频、latent 和版本信息文件移入系统回收站？此操作不支持 Ctrl+Z。需要手动从回收站还原全部文件，再使用「关联已有文件夹」重新关联。',
    },
    ja: {
        generate_selected_keyframe: "選択キーフレームのプレビューサンプリング",
        delete_all: 'すべて削除', removed_all: '一覧のすべてのプレビューと動画・latent・バージョン情報をごみ箱に移動しますか？Ctrl+Z では復元できません。',
        batch: '一括操作', unlink: '関連付け解除（ファイルを保持）', unlink_all: 'すべての関連付けを解除',
        unlink_all_previews: 'すべてのプレビューサンプルの関連付けを解除',
        confirm_unlink_all_previews: 'ロック中のトラックも含め、{clips} 個のディレクター Clip からプレビューサンプル {versions} 件の関連付けを解除しますか？ファイルはディスクに残ります。Ctrl+Z で元に戻せます。',
        associate: '既存プレビューを関連付け', no_match: 'この Clip のプレビューが見つかりません。', hd: '高解像度版を生成', segment: 'キーフレーム {interval} · {part}/{parts}', start: 'Clip 内開始 {time}',
        previous_clip: '前の Clip', next_clip: '次の Clip', previous_keyframe: '前のキーフレーム', next_keyframe: '次のキーフレーム', keyframe_position: 'キーフレーム {index}/{total}', disable_all: '全プレビューを無効にする', generated: '生成日時 {time}', unknown_time: '不明',
        playback_mode: "プレビュー版モード", playback_hint: "各 Clip の最新の有効なプレビューをタイムラインで再生", playback_exit: "プレビュー版モードを終了",
        generate_all: "全クリップのプレビューバッチ生成", generate_selected: "選択クリップのプレビューバッチ生成",
        title: 'プレビューサンプリング管理', generate: 'プレビューバッチ生成',
        empty: '候補はまだありません。低解像度プレビューと latent を生成してください。',
        hint_label: 'プレビューサンプリングの説明', hint: '実行時は最新の有効なプレビュー latent から二次生成します。無効な候補も再生できます。削除すると動画・latent・バージョン情報をごみ箱に移動します。Ctrl+Z では復元できません。',
        enabled: '有効', disabled: '無効', remove: '候補を削除', close: '閉じる',
        no_video: 'プレビュー動画がありません。', unavailable: 'H3 Video Generator をこのタイムラインに接続してください。',
        failed: '実行失敗：{message}', prompt: 'プレビューのプロンプト', delete_failed: '削除失敗：{message}', removed: '動画・latent・バージョン情報をごみ箱に移動しますか？Ctrl+Z は使えません。すべてのファイルをごみ箱から手動で復元し、「既存プレビューを関連付け」で再登録してください。',
    },
});

export function draftCountLabel(rows = [], title = draftT('title')) {
    return `${title} (${rows.filter(row => row.enabled !== false).length}/${rows.length})`;
}

export function draftStartTime(row) {
    const part = row.keyframe_segment;
    const fps = Math.max(1, Math.round(Number(part?.fps || row.fps) || 24));
    const frames = Math.max(0, Math.round(Number(part?.start_frame) || 0));
    const seconds = Math.floor(frames / fps);
    return `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}.${String(frames % fps).padStart(2, '0')}`;
}

export function draftGeneratedTime(row) {
    const stamp = row.source_output?.match(/(?:^|[/\\])(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})_/);
    return stamp ? `${stamp[1]}-${stamp[2]}-${stamp[3]} ${stamp[4]}:${stamp[5]}:${stamp[6]}` : '';
}

export class H3DraftVersions {
    constructor(editor, host, inline = false) {
        this.editor = editor;
        if (inline) {
            this.inline = host;
            return;
        }
        this.dialog = document.createElement('cap-dialog');
        this.dialog.className = 'cat-te-h3-drafts';
        this.dialog.setAttribute('close-label', draftT('close'));
        host.append(this.dialog);
        this.dialog.addEventListener('close', () => this.stop());
    }

    stop() {
        if (this.inline) {
            if (this.inline.contains(this.editor._outputVideoHoverAnchor)) this.editor._hideOutputVideoHoverPreview();
        } else this.dialog.querySelectorAll('video').forEach(video => video.pause());
    }

    open(clip, interval = null) {
        if (!clip) return;
        this.clipId = clip.id;
        this.interval = interval;
        this.previewId = null;
        this.render();
        if (this.dialog && !this.dialog.open) this.dialog.show();
        void this.editor._restoreH3DraftHistory(clip).catch(() => {});
    }

    clips() {
        return (this.editor._timeline?.tracks || [])
            .filter(track => String(track.type).toLowerCase() === 'image')
            .flatMap(track => [...track.clips].sort((a, b) => a.startTime - b.startTime || String(a.id).localeCompare(String(b.id))));
    }

    followSelection(clip) {
        if (!this.dialog.open || !clip || this.clipId === clip.id
            || String(clip.track?.type).toLowerCase() !== 'image') return;
        this.open(clip);
    }

    keyframes(clip) {
        const director = this.editor._directorKeyframes;
        const target = director?.target(clip);
        if (!target) return [];
        const fps = this.editor.getFps();
        const points = new Map();
        for (const point of director.points(target)) {
            if (point.time < target.start - 1e-7 || point.time >= target.start + target.duration - 1e-7) continue;
            const frame = Math.round((point.time - target.start) / target.rate * fps);
            points.set(frame, point);
        }
        return [...points].sort(([a], [b]) => a - b).map(([frame, point]) => ({frame, point}));
    }

    step(delta) {
        if (this.interval) {
            const clip = this.editor._findClipById(this.clipId);
            if (!clip) return;
            const points = this.keyframes(clip);
            if (points.length < 2) return;
            const index = points.findIndex(({frame}) => frame === this.interval.start_frame);
            if (index < 0) return;
            const next = points[(index + delta + points.length) % points.length];
            this.editor._directorKeyframes.select(this.editor._directorKeyframes.target(clip), next.point);
            const run = selectedKeyframeRun(this.editor)?.keyframe_runs[0];
            if (run) {
                this.interval = {...run.intervals[0], fps: run.fps, reference: run.reference};
                this.previewId = null;
                this.render();
            }
            return;
        }
        const clips = this.clips();
        const index = clips.findIndex(clip => clip.id === this.clipId);
        if (index < 0 || clips.length < 2) return;
        const next = clips[(index + delta + clips.length) % clips.length];
        this.editor._timeline.selectClip(next);
        this.followSelection(next);
    }

    change(update, clipId = this.clipId, undo = true) {
        const clip = this.editor._findClipById(clipId);
        if (!clip || (undo && clip.track?.locked)) return;
        if (undo) this.editor._recordUndo();
        update(this.editor._ensureClipMeta(clip));
        this.editor._saveToWidgets();
        if (this.editor._selClip?.id === clip.id) {
            this.editor._setVisualSettingsEnabled(true, this.editor._ensureClipMeta(clip));
        }
        this.refreshAfterChange(clip.id);
        if (this.editor._draftPreviewMode && this.editor._timeline?._playing) this.editor._startAudioPlayback();
    }

    refreshAfterChange(clipId = this.clipId) {
        if (!this.inline) {
            this.render();
            return;
        }
        const manager = this.editor._h3DraftVersions;
        if (manager.dialog.open && manager.clipId === clipId) manager.render();
    }

    disableAll(clips = this.clips(), interval = null) {
        const targets = clips.filter(clip => !clip.track?.locked)
            .map(clip => ({clip, ids: new Set(this.rows(clip, interval).filter(row => row.enabled !== false).map(row => row.id))}))
            .filter(target => target.ids.size);
        if (!targets.length) return;
        this.editor._recordUndo();
        for (const {clip, ids} of targets) {
            const meta = this.editor._ensureClipMeta(clip);
            meta.h3Drafts = meta.h3Drafts.map(row => ids.has(row.id) ? {...row, enabled: false} : row);
        }
        this.saveBatchChanges(targets);
    }

    saveBatchChanges(targets) {
        this.editor._saveToWidgets();
        if (targets.some(({clip}) => clip.id === this.editor._selClip?.id)) {
            this.editor._setVisualSettingsEnabled(true, this.editor._ensureClipMeta(this.editor._selClip));
        }
        this.editor._scheduleProgramPreview();
        if (this.editor._timeline?._playing) this.editor._startAudioPlayback();
        if (this.inline || this.dialog.open) this.refreshAfterChange();
    }

    unlink(clip, ids) {
        if (!clip || clip.track?.locked) return;
        const selected = new Set(ids);
        const rows = this.editor._ensureClipMeta(clip).h3Drafts || [];
        const removed = rows.filter(row => selected.has(row.id)).map(row => row.id);
        if (!removed.length) return;
        this.change(meta => this.unlinkFromMeta(meta, new Set(removed)), clip.id);
        this.editor._scheduleProgramPreview();
    }

    unlinkFromMeta(meta, ids) {
        // Keep exclusions local to the Clip so history replay skips unlinked samples
        // and other Clips can still use the same files.
        meta.h3DraftRemoved = [...new Set([...(meta.h3DraftRemoved || []), ...ids])];
        meta.h3Drafts = meta.h3Drafts.filter(row => !ids.has(row.id));
    }

    clipsWithDrafts() {
        return this.clips().map(clip => ({clip, meta: this.editor._meta.get(clip.id)}))
            .filter(({meta}) => meta?.h3Drafts?.length);
    }

    async unlinkAll() {
        let targets = this.clipsWithDrafts();
        if (!targets.length) return;
        const editor = this.editor;
        const loadSeq = editor._loadSeq;
        const openGen = editor._openGen;
        const confirmed = await showCapConfirm(draftT('confirm_unlink_all_previews', {
            clips: targets.length,
            versions: targets.reduce((count, {meta}) => count + meta.h3Drafts.length, 0),
        }), {title: draftT('unlink_all_previews'), confirmLabel: T('clear_links_btn'), cancelLabel: T('cancel_btn')});
        if (!confirmed || editor._destroyed || editor._loadSeq !== loadSeq || editor._openGen !== openGen) return;

        // Sampling can finish while the confirmation is open. Include newly linked
        // versions in both the undo snapshot and the Clip's replay exclusions.
        targets = this.clipsWithDrafts();
        if (!targets.length) return;
        editor._recordUndo();
        for (const {meta} of targets) {
            this.unlinkFromMeta(meta, new Set(meta.h3Drafts.map(row => row.id)));
        }
        this.saveBatchChanges(targets);
    }

    async deleteVersions(clip, rows) {
        if (!rows.length || clip.track?.locked) return;
        const openGen = this.editor._openGen;
        try {
            const confirmed = rows.length === 1 ? await this.editor._confirmDraftRemoval()
                : await showCapConfirm(draftT('removed_all'), {title: draftT('delete_all'),
                    confirmLabel: T('delete_btn'), cancelLabel: T('cancel_btn')});
            if (!confirmed) return;
            this.stop();
            for (const row of rows) {
                if (this.editor._openGen !== openGen || this.editor._findClipById(clip.id) !== clip || clip.track?.locked) return;
                await this.editor._requestH3DraftFiles('delete', {id: row.id});
                if (this.editor._openGen !== openGen || this.editor._findClipById(clip.id) !== clip) return;
                this.editor._deletedH3DraftIds ||= new Set();
                this.editor._deletedH3DraftIds.add(row.id);
                this.change(meta => {
                    meta.h3DraftRemoved = [...(meta.h3DraftRemoved || []), row.id];
                    meta.h3Drafts = meta.h3Drafts.filter(item => item.id !== row.id);
                }, clip.id, false);
            }
        } catch (error) {
            showCapAlert(draftT('delete_failed', {message: error.message}));
        } finally {
            this.render();
        }
    }

    associate(clip) {
        this.stop();
        const editor = this.editor;
        const openGen = editor._openGen;
        const interval = this.interval ? {...this.interval} : null;
        const linked = () => editor._ensureClipMeta(clip).h3Drafts || [];
        return editor._openOutputMediaPicker(clip, 'video', {
            title: draftT('associate'),
            linked,
            load: async () => {
                const result = await editor._requestH3DraftFiles('associate', {
                    directory: 'capricorncd-timeline/h3_drafts', clip_id: clip.id,
                });
                return result.versions.filter(row => this.inInterval(row, interval))
                    .map(row => ({...row, mtime: Date.parse(draftGeneratedTime(row).replace(' ', 'T')) / 1000 || 0}));
            },
            add: row => {
                if (editor._openGen !== openGen || editor._findClipById(clip.id) !== clip
                    || clip.track?.locked || linked().some(item => item.id === row.id)) return false;
                const {mtime, durationPromise, duration_sec, ...version} = row;
                this.change(meta => {
                    editor._deletedH3DraftIds?.delete(row.id);
                    meta.h3DraftRemoved = (meta.h3DraftRemoved || []).filter(id => id !== row.id);
                    meta.h3Drafts = [{...version, enabled: true}, ...(meta.h3Drafts || [])];
                }, clip.id);
                return true;
            },
        });
    }

    inInterval(row, interval) {
        const part = row.keyframe_segment;
        return !interval || (part && part.fps === interval.fps && part.start_frame >= interval.start_frame
            && part.end_frame <= interval.end_frame);
    }

    rows(clip, interval = this.interval) {
        return (this.editor._ensureClipMeta(clip).h3Drafts || []).filter(row => this.inInterval(row, interval));
    }

    renderHeader(clip) {
        const title = document.createElement('span');
        title.className = 'cat-te-h3-drafts-title';
        title.textContent = `${clip.name || clip.id} · ${draftT('title')}`;
        const points = this.interval ? this.keyframes(clip) : [];
        const pointIndex = points.findIndex(({frame}) => frame === this.interval?.start_frame);
        if (pointIndex >= 0) title.textContent += ` · ${draftT('keyframe_position', {index: pointIndex + 1, total: points.length})}`;
        const header = document.createElement('div');
        header.slot = 'title';
        header.className = 'cat-te-h3-draft-actions';
        const clips = this.clips();
        const index = clips.findIndex(item => item.id === clip.id);
        header.append(title);
        this.dialog.append(header);
        for (const [delta, key, icon] of [[-1, 'previous_clip', 'chevronLeft'], [1, 'next_clip', 'chevronRight']]) {
            const button = document.createElement('cap-button');
            button.slot = delta < 0 ? 'previous' : 'next';
            button.setAttribute('shape', 'circle');
            button.setAttribute('size', 'large');
            button.title = draftT(this.interval ? (delta < 0 ? 'previous_keyframe' : 'next_keyframe') : key);
            button.setAttribute('aria-label', button.title);
            button.innerHTML = iconHtml(icon, 20);
            button.disabled = this.interval ? points.length < 2 || pointIndex < 0 : clips.length < 2 || index < 0;
            button.addEventListener('click', () => this.step(delta));
            this.dialog.append(button);
        }
    }

    render() {
        const clip = this.editor._findClipById(this.clipId);
        const host = this.inline || this.dialog;
        if (!clip) { this.dialog?.close(); this.inline?.replaceChildren(); return; }
        if (this.inline?.hidden) return;
        const rows = [...this.rows(clip)].sort((a, b) => draftGeneratedTime(b).localeCompare(draftGeneratedTime(a)));
        const current = rows.find(row => row.id === this.previewId) || rows[0];
        const listScroll = host.querySelector(".cat-te-h3-drafts-list")?.scrollTop || 0;
        this.stop();
        host.replaceChildren();
        if (this.dialog) this.renderHeader(clip);
        const body = document.createElement('div');
        body.className = 'cat-te-h3-drafts-body cat-te-h3-drafts-manager-body';
        if (!rows.length) {
            const empty = document.createElement('p');
            empty.className = 'cat-te-h3-drafts-hint';
            empty.textContent = draftT('empty');
            body.append(empty);
        }
        let layout = body;
        if (!this.inline) {
            layout = document.createElement('div');
            layout.className = 'cat-te-h3-drafts-layout';
            body.append(layout);
        }
        const list = document.createElement('div');
        list.className = 'cat-te-h3-drafts-list';
        if (this.inline) list.addEventListener('scroll', () => this.stop(), {passive: true});
        for (const row of rows) {
            const card = document.createElement('div');
            card.className = 'cat-te-h3-draft-row';
            card.classList.toggle('is-playing', current?.id === row.id);
            if (this.inline && row.file) {
                card.addEventListener('mouseenter', () => this.editor._showOutputVideoHoverPreview(card, row.file));
                card.addEventListener('mouseleave', () => this.editor._scheduleOutputVideoHoverHide());
            }
            const select = () => {
                if (this.inline && current?.id === row.id) {
                    if (row.file) this.editor._showOutputVideoHoverPreview(card, row.file);
                    return;
                }
                this.previewId = row.id;
                this.render();
                if (this.inline && row.file) this.editor._showOutputVideoHoverPreview(this.inline.querySelector('.is-playing'), row.file);
            };
            card.addEventListener('click', event => {
                if (!event.target.closest('cap-button, input, label, details')) select();
            });
            const label = document.createElement('label');
            const enabled = document.createElement('input');
            enabled.type = 'checkbox';
            enabled.checked = row.enabled !== false;
            enabled.disabled = !!clip.track?.locked;
            enabled.addEventListener('change', () => this.change(m => {
                m.h3Drafts = m.h3Drafts.map(item => item.id === row.id ? {...item, enabled: enabled.checked} : item);
            }));
            label.append(enabled, document.createTextNode(draftT(row.enabled === false ? 'disabled' : 'enabled')));
            const view = document.createElement('cap-button');
            view.setAttribute('align', 'start');
            view.setAttribute('truncate', '');
            view.setAttribute('aria-pressed', String(current?.id === row.id));
            view.textContent = `${row.width} × ${row.height} · seed ${row.seed}`;
            view.title = view.textContent;
            view.addEventListener('click', select);
            const actions = document.createElement('div');
            actions.className = 'cat-te-h3-draft-actions';
            const unlink = document.createElement('cap-button');
            unlink.setAttribute('size', 'small');
            unlink.setAttribute('shape', 'square');
            unlink.title = draftT('unlink');
            unlink.setAttribute('aria-label', unlink.title);
            unlink.innerHTML = iconHtml('unlink', 16);
            unlink.disabled = !!clip.track?.locked;
            unlink.addEventListener('click', () => this.unlink(clip, [row.id]));
            const remove = document.createElement('cap-button');
            remove.setAttribute('size', 'small');
            remove.setAttribute('variant', 'danger');
            remove.setAttribute('shape', 'square');
            remove.title = draftT('remove');
            remove.setAttribute('aria-label', remove.title);
            remove.innerHTML = iconHtml('trash', 16);
            remove.disabled = !!clip.track?.locked;
            remove.addEventListener('click', async () => {
                remove.disabled = true;
                try { await this.deleteVersions(clip, [row]); }
                finally { if (remove.isConnected) remove.disabled = !!clip.track?.locked; }
            });
            const folder = document.createElement('cap-button');
            folder.setAttribute('size', 'small');
            folder.setAttribute('shape', 'square');
            folder.title = T('open_folder_btn');
            folder.setAttribute('aria-label', folder.title);
            folder.innerHTML = iconHtml('folderOpen', 16);
            folder.disabled = !row.file;
            folder.addEventListener('click', async () => {
                folder.disabled = true;
                try { await this.editor._revealOutput({ filename: row.file }); }
                finally { folder.disabled = !row.file; }
            });
            const details = document.createElement('cap-button');
            details.setAttribute('size', 'small');
            details.textContent = T('project_video_details');
            details.addEventListener('click', () => {
                this.stop();
                this.editor._openProjectVideoDetails(row, {
                    clip_id: String(clip.id), seed: row.seed, keyframe_segment: row.keyframe_segment,
                    prompts: [{id: 'h3_clip_prompt', name: 'prompt', text: row.prompt || ''}],
                });
            });
            const hd = document.createElement('cap-button');
            hd.setAttribute('size', 'small');
            hd.textContent = draftT('hd');
            hd.disabled = !!clip.track?.locked;
            hd.addEventListener('click', async () => {
                hd.disabled = true;
                try {
                    const part = row.keyframe_segment;
                    await this.editor._runAllActiveClipsDownstream({clips: [clip], h3Generation: {
                        action: 'refine', version_id: row.id,
                        ...(part ? {keyframe_runs: [{clip_id: String(clip.id), clip_start_ms: Math.round(clip.startTime * 1000),
                            fps: part.fps, intervals: [{start_frame: part.start_frame, end_frame: part.end_frame, prompt: row.prompt || ''}]}]} : {}),
                    }});
                } catch (error) { showCapAlert(draftT('failed', {message: error.message})); }
                finally { if (hd.isConnected) hd.disabled = !!clip.track?.locked; }
            });
            actions.append(hd, details, folder, unlink, remove);
            const timing = document.createElement('div');
            const part = row.keyframe_segment;
            timing.textContent = (part ? draftT('segment', part) + ' · ' : '') + draftT('start', {time: draftStartTime(row)});
            const generated = document.createElement('small');
            generated.style.color = 'var(--cat-muted)';
            generated.textContent = draftT('generated', {time: draftGeneratedTime(row) || draftT('unknown_time')});
            card.append(timing, generated, view, label, actions);
            list.append(card);
        }
        layout.append(list);
        if (current) {
            const detail = document.createElement(this.inline ? 'details' : 'div');
            detail.className = 'cat-te-h3-draft-detail';
            if (!this.inline) {
                const video = document.createElement('video');
                video.controls = true;
                video.autoplay = true;
                video.loop = true;
                video.playsInline = true;
                video.preload = 'metadata';
                const status = document.createElement('cap-status-message');
                if (current.file) video.src = this.editor._outputVideoUrl(current.file);
                else { video.hidden = true; status.setStatus(draftT('no_video')); }
                video.addEventListener('error', () => status.setStatus(draftT('no_video'), 'error'));
                detail.append(video, status);
            }
            const heading = document.createElement(this.inline ? 'summary' : 'h4');
            heading.textContent = draftT('prompt');
            const promptField = document.createElement('cap-readonly-prompt');
            promptField.setAttribute('aria-label', draftT('prompt'));
            promptField.value = current.prompt || '';
            detail.append(heading, promptField);
            if (this.inline) list.querySelector('.is-playing').append(detail);
            else layout.append(detail);
        }
        const footer = document.createElement('div');
        footer.slot = 'footer';
        footer.className = 'cat-te-h3-draft-actions';
        const info = document.createElement('cap-help-icon');
        info.className = 'cat-te-h3-draft-info';
        info.setAttribute('icon', 'info');
        info.configure(draftT('hint_label'), draftT('hint'));
        footer.append(info);
        const batch = document.createElement('cap-dropdown-button');
        batch.textContent = draftT('batch');
        batch.disabled = !!clip.track?.locked || !rows.length;
        batch.bindMenu(() => {
            const rect = batch.getBoundingClientRect();
            return this.editor._buildCtxMenu([
                {label: draftT('unlink_all'), icon: 'unlink', fn: () => this.unlink(clip, rows.map(row => row.id))},
                {label: draftT('disable_all'), icon: 'eyeOff', disabled: !rows.some(row => row.enabled !== false),
                    fn: () => this.disableAll([clip], this.interval)},
                {label: draftT('delete_all'), icon: 'trash', danger: true, fn: () => this.deleteVersions(clip, rows)},
            ], rect.left, rect.bottom + 4, {ignoreNextClick: false});
        });
        footer.append(batch);
        if (current?.prompt) {
            const restore = document.createElement('cap-button');
            const update = {id: String(clip.id), text: current.prompt, segment: current.keyframe_segment};
            restore.textContent = T('video_prompts_restore');
            restore.title = T('video_prompts_restore_hint');
            restore.disabled = !this.editor._generatedPromptTarget(update);
            restore.addEventListener('click', () => {
                const count = this.editor._fillGeneratedPrompts([update]);
                restore.textContent = T('video_prompts_restored', {n: count});
            });
            footer.append(restore);
        }
        const associate = document.createElement('cap-button');
        associate.textContent = draftT('associate'); associate.disabled = !!clip.track?.locked;
        associate.addEventListener('click', () => this.associate(clip));
        footer.append(associate);
        if (!this.inline) {
            const action = 'draft';
            const button = document.createElement('cap-button');
            button.textContent = draftT('generate');
            button.disabled = !!clip.track?.locked;
            button.addEventListener('click', async () => {
                button.disabled = true;
                try {
                    if (this.interval) {
                        const {fps, reference, ...interval} = this.interval;
                        await this.editor._runAllActiveClipsDownstream({clips: [clip], h3Generation: {action,
                            keyframe_runs: [{clip_id: String(clip.id), clip_start_ms: Math.round(clip.startTime * 1000), fps,
                                ...(reference ? {reference} : {}), intervals: [interval]}]}});
                    } else await this.editor._runH3Stage(clip, action);
                }
                catch (error) { showCapAlert(draftT("failed", {message: error.message})); }
                finally { if (button.isConnected) button.disabled = false; }
            });
            footer.append(button);
        }
        host.append(body, footer);
        list.scrollTop = listScroll;
    }
}
