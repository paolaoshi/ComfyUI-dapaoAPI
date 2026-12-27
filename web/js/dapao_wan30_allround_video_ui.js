import { app } from "../../../scripts/app.js";
import { api } from "../../../scripts/api.js";

const LOW_COST = "DapaoHappyWanMiaobiVideo";
const PRIME = "DapaoHappyWanPrimeVideo";
const HAPPY_TYPES = [LOW_COST, "DapaoHappyWanVideo", PRIME];
const WAN4 = "DapaoWan4BenefitVideo";
const BENEFITS = ["DapaoSeedance25BenefitVideo", "DapaoSeedance26BenefitVideo", WAN4];
const KLING45 = "DapaoKling45VideoNode";
const MUSE2 = "DapaoMuse2VideoNode";
const SEED_AUDIO = "DapaoSeedAudio15Node";
const NODE_TYPES = [KLING45, MUSE2, SEED_AUDIO, ...BENEFITS, ...HAPPY_TYPES, "DapaoWan30AllroundVideoNode", "DapaoWan30OfficialAllroundVideoNode"];
const REGISTER_URL = "https://api.dapaoai.com/sign-up?aff=vcOZ";
const REGISTER_NAME = "👉点此注册API密钥👈";
const RETIRED_MODELS = new Set(["wan3.0-fast", "wan3.0-video"]);
const VIDEO_MODELS = new Set(["wan3.0-video-official", "wan3.0-video-prime-official"]);

function nodeType(node) { return node?.comfyClass || node?.type || ""; }
function widget(node, name) { return node?.widgets?.find(item => item.name === name) || null; }
function value(node, name, fallback = "") { return widget(node, name)?.value ?? fallback; }
function setInputHidden(node, name, hidden) {
    const target = node?.inputs?.find(item => item.name === name);
    if (target) target.hidden = Boolean(hidden);
}
function isPress(event) {
    const type = String(event?.type || "");
    const liteDown = globalThis.LiteGraph?.pointerevents_method
        ? `${globalThis.LiteGraph.pointerevents_method}down` : "";
    return ["pointerdown", "mousedown", "click", liteDown].includes(type);
}

function ensureRegisterButton(node) {
    if (!node?.addCustomWidget || node.__wan30Register) return;
    for (const name of ["点击此处注册API密钥", REGISTER_NAME]) {
        const old = widget(node, name);
        const index = old ? node.widgets.indexOf(old) : -1;
        if (index >= 0) node.widgets.splice(index, 1);
    }
    const button = {
        name: REGISTER_NAME, type: "DAPAO_WAN30_REGISTER", serialize: false,
        _area: null, _hovered: false,
        computeSize() { return [220, 38]; },
        draw(ctx, nodeRef, width, y, height) {
            const liveWidth = Math.max(220, Number(nodeRef?.size?.[0]) || Number(width) || 220);
            const x = 8, top = y + 3, buttonHeight = Math.max(30, height - 6), buttonWidth = liveWidth - 16;
            ctx.save();
            ctx.fillStyle = this._hovered ? "#d99524" : "#a96b1b";
            ctx.beginPath(); ctx.roundRect(x, top, buttonWidth, buttonHeight, 8); ctx.fill();
            ctx.strokeStyle = this._hovered ? "#ffd36a" : "#d49a42"; ctx.lineWidth = 1.5; ctx.stroke();
            ctx.fillStyle = "#fff7df"; ctx.font = "bold 13px sans-serif";
            ctx.textAlign = "center"; ctx.textBaseline = "middle";
            ctx.fillText(REGISTER_NAME, liveWidth / 2, top + buttonHeight / 2); ctx.restore();
            this._area = { x, y: top, width: buttonWidth, height: buttonHeight };
        },
        mouse(event, pos, nodeRef) {
            const a = this._area;
            if (!a) return false;
            const inside = pos[0] >= a.x && pos[0] <= a.x + a.width && pos[1] >= a.y && pos[1] <= a.y + a.height;
            if (event?.type === "pointermove") {
                this._hovered = inside; nodeRef.setDirtyCanvas?.(true, true); return inside;
            }
            if (inside && isPress(event)) {
                const opened = window.open(REGISTER_URL, "_blank", "noopener,noreferrer");
                if (opened) opened.opener = null;
                return true;
            }
            return false;
        },
    };
    node.addCustomWidget(button);
    node.__wan30Register = button;
}

function ensurePriceLabel(node) {
    if (!node?.addCustomWidget || node.__wan30Price) return;
    const label = {
        name: "💰 按服务端最终输出秒数和模型价格结算", type: "DAPAO_WAN30_PRICE", serialize: false,
        computeSize() { return [220, 24]; },
        draw(ctx, nodeRef, width, y) {
            const liveWidth = Number(nodeRef?.size?.[0]) || Number(width) || 420;
            ctx.save(); ctx.fillStyle = "#d8bd89"; ctx.font = "12px sans-serif";
            ctx.textAlign = "center"; ctx.fillText(this.name, liveWidth / 2, y + 16); ctx.restore();
        },
    };
    node.addCustomWidget(label); node.__wan30Price = label;
}

function refreshHappywan(node) {
    const label = node.__wan30Price;
    if (!label) return;
    if (nodeType(node) !== LOW_COST) {
        const seconds = String(value(node, "输出秒数"));
        const prime = nodeType(node) === PRIME;
        const edition = prime ? "Prime" : "标准版";
        if (value(node, "玩法") === "视频编辑" && seconds !== "-1") {
            label.name = "视频编辑请选择 -1（智能时长）和自适应比例";
        } else if (seconds === "-1") {
            label.name = "💰 " + edition + " · 智能时长 · 最多预扣 45 秒输出费用";
        } else {
            const duration = seconds ? " · 固定 " + seconds + " 秒" : "";
            label.name = "💰 " + edition + duration + (prime
                ? " · 输入与输出分别计费 · 4K 仅 MP4"
                : " · 输入与输出合计计费");
        }
        return;
    }
    const mode = value(node, "玩法");
    const form = {
        mode, seconds: value(node, "输出秒数"), resolution: value(node, "分辨率"),
        key: value(node, "🔑 API密钥"),
    };
    // A delayed response from an older selection cannot replace this quote.
    clearTimeout(label.timer);
    const sequence = label.sequence = (label.sequence || 0) + 1;
    label.name = "💰 正在查询报价…";
    label.timer = setTimeout(async () => {
        try {
            const response = await api.fetchApi("/dapao/happywan-miaobi/quote", {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify(form),
            });
            const price = await response.json();
            if (sequence !== label.sequence) return;
            if (!response.ok || !Number.isFinite(price.total) || price.total <= 0) throw Error();
            label.name = "💰 低价版 · 预计 ¥" + Number(price.total.toFixed(4)) + " · 仅计输出时长";
        } catch {
            if (sequence === label.sequence) label.name = "💰 报价暂不可用，请检查 API 密钥";
        }
        node.setDirtyCanvas?.(true, true);
    }, 350);
}

function refreshQuotedMedia(node) {
    const label = node.__wan30Price;
    if (!label) return;
    const audio = nodeType(node) === SEED_AUDIO;
    const kling = nodeType(node) === KLING45;
    const direct = audio || kling || nodeType(node) === MUSE2;
    const video = !!node.inputs?.some(input => /^(视频\d+|参考视频链接)$/.test(input.name) && input.link != null);
    const form = audio ? {node: SEED_AUDIO, key: value(node, "🔑 API密钥")} : {
        node: nodeType(node), seconds: Number(value(node, "输出秒数", 5)),
        resolution: value(node, "分辨率", kling ? "480P" : "720P"), video,
        key: value(node, "🔑 API密钥"),
    };
    if (kling) {
        const draft = value(node, "模式") === "样片转正片";
        const resume = value(node, "操作") === "恢复原任务";
        if (draft) form.draft = String(value(node, "样片任务ID")).trim();
        for (const name of ["首帧", "首帧链接", "尾帧", "尾帧链接"]) setInputHidden(node, name, resume || draft);
        for (const name of ["分辨率", "输出秒数", "比例", "提示词", "水印", "模式", "样片任务ID", "原任务ID"]) {
            const item = widget(node, name);
            if (!item) continue;
            const linked = node.inputs?.some(i => ["首帧", "首帧链接"].includes(i.name) && i.link != null);
            item.disabled = name === "原任务ID" ? !resume && !item.value : resume ||
                (name === "样片任务ID" ? !draft && !item.value : (draft && !["模式", "水印"].includes(name)) ||
                    (name === "比例" && linked));
        }
    }
    clearTimeout(label.timer);
    const sequence = label.sequence = (label.sequence || 0) + 1;
    if ((direct || form.node === WAN4) && value(node, "操作") === "恢复原任务") {
        label.name = "只查询原任务，请填写任务 ID";
        return;
    }
    if (form.node === WAN4 && String(form.resolution).trim().toUpperCase() === "480P") {
        label.name = "480P 暂停新建，请手动选择 720P 或 1080P";
        return;
    }
    label.name = "💰 正在查询报价…";
    label.timer = setTimeout(async () => {
        try {
            const endpoint = direct ? "/dapao/direct-media/quote" : "/dapao/benefit-video/quote";
            const response = await api.fetchApi(endpoint, {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify(form),
            });
            const price = await response.json();
            if (sequence !== label.sequence) return;
            if (!response.ok || !Number.isFinite(price.total) || price.total <= 0) throw Error();
            const total = "¥" + Number(price.total.toFixed(3));
            if (kling) {
                const mode = form.draft !== undefined ? "样片转 1080P" : form.resolution + " · " + form.seconds + " 秒";
                label.name = "💰 " + mode + " · 共 ¥" + Number(price.total.toFixed(4));
            } else if (audio) {
                const format = value(node, "格式", "mp3");
                label.name = "💰 " + total + " / 次" + (format === "opus" ? " · Opus 忽略采样率" : " · 按次计费");
            } else if (direct) {
                label.name = "💰 " + form.resolution + " · " + form.seconds + " 秒 · 共 " + total + " · 参考不加价";
            } else {
                label.name = "💰 " + form.resolution + (video ? " · 有视频参考" : " · 无视频参考") + " · " + total + " / 条";
            }
        } catch {
            if (sequence === label.sequence) label.name = "💰 暂无报价，请检查妙笔密钥或使用仅报价";
        }
        node.setDirtyCanvas?.(true, true);
    }, 350);
}

function refresh(node) {
    if (!NODE_TYPES.includes(nodeType(node))) return;
    ensureRegisterButton(node); ensurePriceLabel(node);
    if (BENEFITS.includes(nodeType(node)) || [MUSE2, SEED_AUDIO, KLING45].includes(nodeType(node))) {
        refreshQuotedMedia(node);
        node.setDirtyCanvas?.(true, true);
        return;
    }
    if (HAPPY_TYPES.includes(nodeType(node))) {
        refreshHappywan(node);
        node.setDirtyCanvas?.(true, true);
        return;
    }
    const mode = String(value(node, "🎛️ 生成模式", "文生视频"));
    const model = String(value(node, "🤖 模型", "wan3.0"));
    const imageMode = mode === "图生视频";
    const frameMode = mode === "首尾帧生视频";
    const referenceMode = mode === "多模态参考";
    setInputHidden(node, "🎬 首帧图", !(imageMode || frameMode));
    setInputHidden(node, "🏁 尾帧图", !frameMode);
    for (let i = 1; i <= 10; i++) setInputHidden(node, `🖼️ 参考图${i}`, !referenceMode);
    for (let i = 1; i <= 5; i++) {
        setInputHidden(node, `🎵 参考音频${i}`, !referenceMode);
        setInputHidden(node, `🎞️ 参考视频${i}`, !(referenceMode && VIDEO_MODELS.has(model)));
    }
    if (node.computeSize) {
        const size = node.computeSize();
        node.setSize([Math.max(430, Number(node.size?.[0]) || 0, size[0]), size[1]]);
    }
    node.setDirtyCanvas?.(true, true);
}

function setup(node) {
    if (!node?.widgets || !NODE_TYPES.includes(nodeType(node))) return;
    for (const target of node.widgets) {
        if (target.__wan30Wrapped) continue;
        const original = target.callback;
        target.callback = function () {
            const result = original?.apply(this, arguments); refresh(node); return result;
        };
        target.__wan30Wrapped = true;
    }
    refresh(node);
}

function migrateWidgetValues(config) {
    const values = Array.isArray(config?.widgets_values) ? [...config.widgets_values] : null;
    if (!values) return config;
    const isJsonBox = item => typeof item === "string" && String(item).trim().startsWith("{");
    if (isJsonBox(values[8]) && isJsonBox(values[9])) {
        values.splice(8, 2, 0, "randomize");
        return { ...config, widgets_values: values };
    }
    return config;
}

function refreshAll() { NODE_TYPES.forEach(type => app.graph?.findNodesByType(type)?.forEach(setup)); }

app.registerExtension({
    name: "Dapao.Wan30AllroundVideo.UI",
    async setup() { api.addEventListener("hot_reload_update", () => [50, 250, 1000].forEach(ms => setTimeout(refreshAll, ms))); },
    nodeCreated(node) { if (NODE_TYPES.includes(nodeType(node))) setTimeout(() => setup(node), 20); },
    loadedGraphNode(node) { if (NODE_TYPES.includes(nodeType(node))) setTimeout(() => setup(node), 50); },
    async beforeRegisterNodeDef(nodeTypeClass, nodeData) {
        if (!NODE_TYPES.includes(nodeData.name)) return;
        for (const name of ["onNodeCreated", "onAdded", "onConfigure"]) {
            const original = nodeTypeClass.prototype[name];
            nodeTypeClass.prototype[name] = function () {
                const args = Array.from(arguments);
                if (name === "onConfigure" && args[0]) args[0] = migrateWidgetValues(args[0]);
                const savedModel = name === "onConfigure" ? args[0]?.widgets_values?.[1] : null;
                const savedResolution = name === "onConfigure" ? args[0]?.widgets_values?.[3] : null;
                const result = original?.apply(this, args);
                if (nodeData.name === WAN4 && String(savedResolution).trim().toUpperCase() === "480P") {
                    const resolution = widget(this, "分辨率");
                    if (resolution) resolution.value = "480P";
                }
                // Keep a retired selection invalid until the user explicitly picks a replacement.
                if (nodeData.name === "DapaoWan30AllroundVideoNode" && RETIRED_MODELS.has(savedModel)) {
                    const model = widget(this, "🤖 模型");
                    if (model) model.value = savedModel;
                }
                this.color = "#141416"; this.bgcolor = "#19191c";
                setTimeout(() => setup(this), name === "onConfigure" ? 50 : 20); return result;
            };
        }
        const changed = nodeTypeClass.prototype.onWidgetChanged;
        nodeTypeClass.prototype.onWidgetChanged = function () {
            const result = changed?.apply(this, arguments); refresh(this); return result;
        };
        const connections = nodeTypeClass.prototype.onConnectionsChange;
        nodeTypeClass.prototype.onConnectionsChange = function () {
            const result = connections?.apply(this, arguments); setTimeout(() => refresh(this), 0); return result;
        };
    },
});

console.log("[Dapao Wan 3.0 Allround Video UI] loaded");
