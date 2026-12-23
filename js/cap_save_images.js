import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { loadExtensionCss } from "./cap_ui.js";
import { t } from "./i18n/seq_to_video.js";
import "./components/OpenFolderButton.js";
import "./components/StatusMessage.js";

function fitSavedImageGrid(root) {
    const images = root.getElementsByTagName("img");
    if (images.length < 2 || !images[0].naturalWidth || !root.clientWidth || !root.clientHeight) return;
    const { cols, cellWidth, cellHeight } = window.comfyAPI.imagePreview.calculateImageGrid(images, root.clientWidth, root.clientHeight);
    root.style.gridTemplateColumns = `repeat(${cols}, ${cellWidth}px)`;
    root.style.gridAutoRows = `${cellHeight}px`;
}

function outputId(node) {
    return app.extensionManager.workflow.nodeToNodeLocatorId(node);
}

function previewKey(node) {
    // Save As can leave two workflow files with the same graph and node IDs.
    const workflow = app.extensionManager?.workflow?.activeWorkflow;
    return JSON.stringify(["cap.savedImages", workflow?.path, app.rootGraph.id, outputId(node)]);
}

function restoreSavedImages(outputs) {
    const root = app.rootGraph;
    if (!root) return;
    for (const graph of [root, ...root.subgraphs.values()]) {
        for (const node of graph.nodes) {
            if (node.comfyClass !== "CAP_SaveImages") continue;
            const images = outputs?.[outputId(node)]?.cap_saved_images;
            if (images?.length) {
                showSavedImages(node, images);
            } else if (!outputs && !node._capSavedImages) {
                // The workflow's output store is empty after a browser or server restart.
                let saved;
                try { saved = JSON.parse(localStorage.getItem(previewKey(node))); }
                catch { continue; }
                if (Array.isArray(saved) && saved.length) showSavedImages(node, saved, false);
            }
        }
    }
}

function showSavedImages(node, images, remember = true) {
    if (remember && app.rootGraph?.id) {
        // Keep only file references on this browser, out of exported workflows and PNGs.
        try { localStorage.setItem(previewKey(node), JSON.stringify(images)); }
        catch { /* The current session still has ComfyUI's node outputs. */ }
    }
    if (!node._capSavedImages) {
        loadExtensionCss("cap_save_images.css");
        const root = document.createElement("div");
        root.className = "cap-saved-images";
        const widget = node.addDOMWidget("cap_saved_images", "saved_images", root, {
            canvasOnly: true,
            hideOnZoom: false,
            margin: 10,
            getMinHeight: () => 220,
        });
        widget.serialize = false;
        const observer = new ResizeObserver(() => fitSavedImageGrid(root));
        observer.observe(root);
        root.addEventListener("load", event => {
            if (event.target === root.firstElementChild?.firstElementChild) fitSavedImageGrid(root);
        }, true);
        const onRemove = widget.onRemove;
        widget.onRemove = function () {
            observer.disconnect();
            onRemove?.apply(this, arguments);
        };
        node._capSavedImages = root;
        node.setSize([Math.max(node.size[0], 300), Math.max(node.size[1], node.computeSize()[1])]);
    }
    const root = node._capSavedImages;
    root.replaceChildren();
    root.style.gridTemplateColumns = "";
    root.style.gridAutoRows = "";
    for (const info of images) {
        const url = `/cap/saved_images/${encodeURIComponent(info.token)}/${encodeURIComponent(info.index)}`;
        const card = document.createElement("div");
        card.className = "cap-saved-image";
        const image = document.createElement("img");
        image.src = api.apiURL(url);
        image.alt = info.filename;
        image.title = info.filename;
        image.loading = "lazy";
        const status = document.createElement("cap-status-message");
        status.hidden = true;
        image.addEventListener("error", () => status.setStatus(`${t("image_unavailable")} ${info.filename}`, "error"));
        const button = document.createElement("cap-open-folder-button");
        button.setAttribute("aria-label", `${t("open_folder")} · ${info.filename}`);
        button.className = "cap-saved-image-folder";
        button.addEventListener("click", async event => {
            event.preventDefault();
            event.stopPropagation();
            if (button.disabled) return;
            button.disabled = true;
            status.setStatus("");
            try {
                const response = await api.fetchApi(`${url}/reveal`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: "{}",
                });
                if (!response.ok) throw new Error(await response.text() || response.statusText);
            } catch (error) {
                status.setStatus(`${t("open_folder_failed")} ${error.message}`, "error");
            } finally {
                button.disabled = false;
            }
        });
        card.append(image, button, status);
        root.appendChild(card);
    }
    node.graph?.setDirtyCanvas(true, true);
}

app.registerExtension({
    name: "Capricorncd.SaveImages",
    onNodeOutputsUpdated(outputs) {
        restoreSavedImages(outputs);
    },
    afterLoadGraph() {
        restoreSavedImages();
    },
    beforeRegisterNodeDef(nodeType, nodeData) {
        if (nodeData.name !== "CAP_SaveImages") return;
        const executed = nodeType.prototype.onExecuted;
        nodeType.prototype.onExecuted = function (message) {
            executed?.apply(this, arguments);
            if (message.cap_saved_images) showSavedImages(this, message.cap_saved_images);
        };
    },
});
