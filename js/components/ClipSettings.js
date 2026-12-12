import "./Button.js";
import { iconHtml } from "../cap_icons.js";
import { t as T } from "../i18n/timeline_editor.js";

export const CLIP_ROLES = [
    { id: "multi_ref", get label() { return T("clip_role_multi_ref"); } },
    { id: "grid_storyboard", get label() { return T("clip_role_grid_storyboard"); } },
    { id: "multi_keyframe", get label() { return T("clip_role_multi_keyframe"); } },
    { id: "first_last", get label() { return T("clip_role_first_last"); } },
    { id: "digital_human", get label() { return T("clip_role_digital_human"); } },
    { id: "t2v", get label() { return T("clip_role_t2v"); } },
    { id: "video_ref", get label() { return T("clip_role_video_ref"); } },
    { id: "video_edit", get label() { return T("clip_role_video_edit"); } },
    { id: "other", get label() { return T("clip_role_other"); } },
];
export const CLIP_AGENTS = [
    { id: "MiniMaxH3", label: "MiniMaxH3" },
    { id: "LTX", label: "LTX" },
    { id: "Bernini", label: "Bernini" },
    { id: "Wan", label: "Wan" },
    { id: "other", get label() { return T("clip_role_other"); } },
];

class ClipSettings extends HTMLElement {
    connectedCallback() {
        if (this.fields) return;
        const seedActions = [...this.children];
        this.innerHTML = `
            <label class="cat-te-clip-setting-row">
              <span>${T("type_label")}</span>
              <select class="cat-te-clip-role" name="clipRole" disabled></select>
            </label>
            <label class="cat-te-clip-setting-row cat-te-clip-role-custom-row" hidden>
              <span>${T("custom_type_label")}</span>
              <input class="cat-te-clip-role-custom" name="clipRoleCustom" type="text" placeholder="${T("enter_type_placeholder")}" disabled />
            </label>
            <label class="cat-te-clip-setting-row">
              <span>${T("video_model_label")}</span>
              <select class="cat-te-clip-agent" name="agent" disabled></select>
            </label>
            <label class="cat-te-clip-setting-row cat-te-clip-agent-custom-row" hidden>
              <span>${T("custom_video_model_label")}</span>
              <input class="cat-te-clip-agent-custom" name="agentCustom" type="text" placeholder="${T("enter_model_name_placeholder")}" disabled />
            </label>
            <label class="cat-te-clip-setting-check">
              <input class="cat-te-use-audio-track" name="useAudioTrackAudio" type="checkbox" disabled />
              <span>${T("use_audio_track_audio_label")}</span>
            </label>
            <label class="cat-te-clip-setting-check" title="${T("auto_prompt_title")}">
              <input class="cat-te-auto-prompt" name="autoPrompt" type="checkbox" disabled />
              <span>${T("auto_prompt_label")}</span>
            </label>
            <label class="cat-te-clip-setting-check" title="${T("save_latent_title")}">
              <input class="cat-te-save-latent" name="saveLatent" type="checkbox" disabled />
              <span>${T("save_latent_label")}</span>
            </label>
            <label class="cat-te-clip-setting-check" title="${T("reference_previous_title")}">
              <input class="cat-te-reference-previous" name="referencePrevious" type="checkbox" disabled />
              <span>${T("reference_previous_label")}</span>
            </label>
            <div class="cat-te-clip-setting-row cat-te-seed-row" title="${T("clip_seed_title")}">
              <span>${T("clip_seed_label")}</span>
              <input class="cat-te-clip-seed" name="seed" type="number" aria-label="${T("clip_seed_label")}" min="-1" max="9007199254740991" step="1" value="-1" disabled />
              <cap-button shape="square" size="small" class="cat-te-clip-seed-random" title="${T("randomize_seed_title")}" aria-label="${T("randomize_seed_title")}" disabled>${iconHtml("refresh", 12)}</cap-button>
            </div>
        `;
        this.fields = {};
        for (const input of this.querySelectorAll("select, input")) {
            this.fields[input.name] = input;
            input.addEventListener("change", () => {
                if (input.disabled) return;
                this._change(input.name, input.type === "checkbox" ? input.checked : input.value.trim());
            });
        }
        for (const {id, label} of CLIP_ROLES) this.fields.clipRole.add(new Option(label, id));
        for (const {id, label} of CLIP_AGENTS) this.fields.agent.add(new Option(label, id));
        this.random = this.querySelector(".cat-te-clip-seed-random");
        this.random.addEventListener("click", () => this._change("seed", null));
        this.random.after(...seedActions);
    }

    _change(field, value) {
        this.dispatchEvent(new CustomEvent("clip-setting-change", {detail: {field, value}}));
    }

    configure(meta, generation, disabled) {
        const fields = this.fields;
        fields.clipRole.value = meta?.clipRole || "multi_ref";
        fields.clipRoleCustom.value = meta?.clipRoleCustom || "";
        fields.agent.value = meta?.agent || "MiniMaxH3";
        fields.agentCustom.value = meta?.agentCustom || "";
        fields.seed.value = generation?.seed ?? -1;
        for (const input of Object.values(fields)) {
            if (input.type === "checkbox") input.checked = !!generation?.[input.name];
            input.disabled = disabled;
        }
        for (const [select, input] of [[fields.clipRole, fields.clipRoleCustom], [fields.agent, fields.agentCustom]]) {
            const custom = select.value === "other";
            input.parentElement.hidden = !custom;
            input.disabled = disabled || !custom;
        }
        this.random.disabled = disabled;
    }
}

if (!customElements.get("cap-clip-settings")) customElements.define("cap-clip-settings", ClipSettings);
