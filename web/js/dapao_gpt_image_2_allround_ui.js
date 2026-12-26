import { app } from "../../../scripts/app.js";
import { api } from "../../../scripts/api.js";

const SEEDREAM_OFFICIAL = "DapaoSeedream55OfficialImageNode";
const NODE_TYPES = ["DapaoOviSvgNode", "DapaoGPTImage2AllroundNode", "DapaoGPTImage25AllroundNode", "DapaoGPTImage26AllroundNode", "DapaoQwenImage3AllroundNode", "DapaoSeedream55ImageNode", SEEDREAM_OFFICIAL];
const REGISTER_URL = "https://api.dapaoai.com/sign-up?aff=vcOZ";
const REGISTER_WIDGET_NAME = "👉点此注册API密钥👈";
const MODEL_MIGRATIONS = {
    DapaoGPTImage26AllroundNode: {
        "gpt-image-2.6-flare": "Flare（普通丨低价丨全分辨率）",
        "gpt-image-2.6-sunburst": "Sunburst（高精丨低价丨全分辨率）",
    },
    DapaoGPTImage2AllroundNode: {"image-2": "image-2（原生丨全分辨率）"},
    DapaoGPTImage25AllroundNode: {
        "gpt-image-2.5-flare": "Flare（普通丨原生丨全分辨率）",
        "gpt-image-2.5-sunburst": "Sunburst（高精丨原生丨全分辨率）",
    },
};

function nodeType(node) {
    return node?.comfyClass || node?.type || "";
}

function widget(node, name) {
    return node?.widgets?.find((item) => item.name === name) || null;
}

function value(node, name, fallback = "") {
    return widget(node, name)?.value ?? fallback;
}

function setWidgetHidden(node, name, hidden) {
    const target = widget(node, name);
    if (target) target.hidden = Boolean(hidden);
}

function ensureRegisterButton(node) {
    if (!node?.addCustomWidget || node.__dapaoRegisterWidget) return;
    for (const legacyName of ["点击此处注册API密钥", "👉点此注册API密钥👈"]) {
        const legacyWidget = widget(node, legacyName);
        if (legacyWidget) {
            const legacyIndex = node.widgets.indexOf(legacyWidget);
            if (legacyIndex >= 0) node.widgets.splice(legacyIndex, 1);
        }
    }
    const registerWidget = {
        name: REGISTER_WIDGET_NAME,
        type: "DAPAO_REGISTER_BUTTON",
        serialize: false,
        _hovered: false,
        _area: null,
        computeSize() {
            return [160, 38];
        },
        draw(ctx, nodeRef, width, y, height) {
            const widgetWidth = Math.max(160, Number(nodeRef?.size?.[0]) || Number(width) || 160);
            const margin = 8;
            const buttonY = y + 3;
            const buttonHeight = Math.max(30, height - 6);
            const radius = 8;
            ctx.save();
            ctx.fillStyle = this._hovered ? "#d99524" : "#a96b1b";
            ctx.beginPath();
            ctx.roundRect(margin, buttonY, widgetWidth - margin * 2, buttonHeight, radius);
            ctx.fill();
            ctx.strokeStyle = this._hovered ? "#ffd36a" : "#d49a42";
            ctx.lineWidth = 1.5;
            ctx.stroke();
            ctx.fillStyle = "#fff7df";
            ctx.font = "bold 13px sans-serif";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(REGISTER_WIDGET_NAME, widgetWidth / 2, buttonY + buttonHeight / 2);
            ctx.restore();
            this._area = { x: margin, y: buttonY, width: widgetWidth - margin * 2, height: buttonHeight };
        },
        mouse(event, pos, nodeRef) {
            const area = this._area;
            if (!area) return false;
            const inside = pos[0] >= area.x && pos[0] <= area.x + area.width &&
                pos[1] >= area.y && pos[1] <= area.y + area.height;
            if (event.type === "pointermove") {
                this._hovered = inside;
                nodeRef.setDirtyCanvas?.(true, true);
                return inside;
            }
            if (["pointerdown", "mousedown", "click"].includes(event.type) && inside) {
                const opened = window.open(REGISTER_URL, "_blank");
                if (opened) opened.opener = null;
                return true;
            }
            return false;
        },
    };
    node.addCustomWidget(registerWidget);
    node.__dapaoRegisterWidget = registerWidget;
}

function refreshOfficial(node) {
    const operation = value(node, "操作", "生成");
    const restore = operation === "恢复原任务";
    const quoteOnly = operation === "仅报价";
    const layers = value(node, "玩法") === "图层拆分";
    const custom = value(node, "🧩 清晰度") === "自定义像素";
    const job = String(value(node, "原任务ID")).trim();
    setWidgetHidden(node, "原任务ID", !restore && !job);
    setWidgetHidden(node, "玩法", restore);
    setWidgetHidden(node, "📝 提示词", restore || quoteOnly);
    setWidgetHidden(node, "🧩 清晰度", restore || layers);
    setWidgetHidden(node, "📐 图片尺寸/比例", restore || layers || custom);
    for (const name of ["宽度", "高度"]) setWidgetHidden(node, name, restore || layers || !custom);
    for (const name of ["图像格式", "背景"]) setWidgetHidden(node, name, restore || layers || quoteOnly);
    for (const name of ["拆层清晰度", "最多输出张数"]) setWidgetHidden(node, name, restore || !layers);
    setWidgetHidden(node, "文字识别", restore || !layers || quoteOnly);
    setWidgetHidden(node, "水印", restore || quoteOnly);
    setWidgetHidden(node, "仅报价参考图张数", !quoteOnly || layers);

    if (!node.__seedreamPrice && node.addCustomWidget) {
        node.__seedreamPrice = {
            name: "💰 正在查询报价…", type: "DAPAO_IMAGE_PRICE", serialize: false,
            computeSize() { return [290, 25]; },
            draw(ctx, owner, width, y) {
                const w = Number(owner?.size?.[0]) || width;
                ctx.save();
                ctx.fillStyle = "#d8bd89";
                ctx.font = "12px sans-serif";
                ctx.textAlign = "center";
                ctx.fillText(this.name, w / 2, y + 16, w - 14);
                ctx.restore();
            },
        };
        node.addCustomWidget(node.__seedreamPrice);
    }
    const label = node.__seedreamPrice;
    if (!label) return;
    clearTimeout(label.timer);
    const sequence = label.sequence = (label.sequence || 0) + 1;
    if (restore || (job && !quoteOnly)) {
        label.name = restore ? "只查询原任务，不会重新提交" : "已填写任务 ID，请切换到恢复原任务";
        return;
    }
    const wires = node.inputs?.filter(i => /^🖼️ 图像\d+$/.test(i.name) && i.link != null).length || 0;
    if (layers && !quoteOnly && wires !== 1) {
        label.name = "图层拆分需要接入 1 张图片";
        return;
    }
    if (!quoteOnly && !layers && value(node, "背景") === "transparent" && value(node, "图像格式") === "jpeg") {
        label.name = "透明输出请选择 PNG";
        return;
    }
    const form = {references: quoteOnly ? (layers ? 1 : Number(value(node, "仅报价参考图张数", 0))) : wires};
    for (const name of ["🔑 API密钥", "玩法", "🧩 清晰度", "📐 图片尺寸/比例", "宽度", "高度", "拆层清晰度", "最多输出张数"]) {
        form[name] = value(node, name);
    }
    label.name = "💰 正在查询报价…";
    label.timer = setTimeout(async () => {
        try {
            const response = await api.fetchApi("/dapao/seedream55-official/quote", {
                method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(form),
            });
            const price = await response.json();
            if (sequence !== label.sequence) return;
            const numbers = layers ? [price.min_total, price.max_total] : [price.total];
            if (!response.ok || price.currency !== "CNY" || price.mode !== (layers ? "range" : "amount")
                || !numbers.every(n => Number.isFinite(n) && n > 0) || numbers[0] > numbers.at(-1)) throw Error();
            const total = numbers.map(n => "¥" + Number(n.toFixed(4))).join("–");
            const basis = layers ? "按实际输出张数和尺寸结算" :
                quoteOnly ? form.references + " 张参考图" : wires ? "按连线预估，提交时按去重张数" : "文生图";
            label.name = "💰 " + total + " · " + basis;
        } catch {
            if (sequence === label.sequence) label.name = "💰 暂无报价，请检查密钥和参数";
        }
        node.setDirtyCanvas?.(true, true);
    }, 350);
}

function refreshNode(node) {
    if (!NODE_TYPES.includes(nodeType(node))) return;
    const model = widget(node, "🤖 模型");
    const aliases = MODEL_MIGRATIONS[nodeType(node)];
    if (model && aliases) {
        model.value = aliases[model.value] || model.value;
        model.tooltip = nodeType(node) === "DapaoGPTImage26AllroundNode"
            ? "选择Flare或Sunburst，再选择1K/2K/4K；最多3张参考图。此节点输出静态图片，价格以妙笔当前模型及账户分组实际结算为准。"
            : "先选择低价或原生渠道，再选择清晰度；两种渠道均支持1K/2K/4K，切换清晰度不会改变所选渠道。旧工作流保留原生路由。费用以妙笔账单为准。";
    }
    if (nodeType(node) !== "DapaoOviSvgNode" && model?.value?.endsWith?.("-ovi")) model.tooltip = "使用妙笔默认分组密钥；普通图选 1K、1:1、每次 1 张，可接 1 张参考图。2.6 矢量图使用 OVI SVG 文生图节点。按实际 Token 结算。";
    const seedream55 = nodeType(node) === "DapaoSeedream55ImageNode";
    if (seedream55 && model) model.tooltip = "Seedream 5.5：1K/2K、十种比例、最多6张参考图，每次1张。基础价0.20元/张，账户倍率另计。";
    const official = nodeType(node) === SEEDREAM_OFFICIAL;
    if (official) refreshOfficial(node);
    const asyncMode = seedream55 || official || Boolean(value(node, "⚡ 异步模式", false));

    // 新版本已移除“模式”控件，模式只由实际图像连线自动决定。
    const legacyModeWidget = widget(node, "🔀 模式");
    if (legacyModeWidget) {
        const legacyIndex = node.widgets.indexOf(legacyModeWidget);
        if (legacyIndex >= 0) node.widgets.splice(legacyIndex, 1);
    }
    setWidgetHidden(node, "🔁 最大轮询秒数", !asyncMode);
    setWidgetHidden(node, "⏱️ 轮询间隔", !asyncMode);

    if (node.computeSize) {
        const computed = node.computeSize();
        const currentWidth = Number(node.size?.[0]) || computed[0];
        node.setSize([Math.max(currentWidth, computed[0]), computed[1]]);
    }
    node.setDirtyCanvas?.(true, true);
}

function wrapCallback(node, target) {
    if (!target || target.__dapaoImage2AllroundWrapped) return;
    const original = target.callback;
    target.callback = function () {
        const result = original?.apply(this, arguments);
        refreshNode(node);
        return result;
    };
    target.__dapaoImage2AllroundWrapped = true;
}

function setup(node) {
    if (!node?.widgets || !NODE_TYPES.includes(nodeType(node))) return;
    ensureRegisterButton(node);
    node.widgets.forEach((target) => wrapCallback(node, target));
    refreshNode(node);
}

function refreshAllNodes() {
    NODE_TYPES.forEach((type) => app.graph?.findNodesByType(type)?.forEach((node) => setup(node)));
}

app.registerExtension({
    name: "Dapao.GPTImage2Allround.UI",
    async setup() {
        api.addEventListener("hot_reload_update", () => {
            [50, 250, 1000].forEach((delay) => setTimeout(refreshAllNodes, delay));
        });
    },
    nodeCreated(node) {
        if (NODE_TYPES.includes(nodeType(node))) setTimeout(() => setup(node), 20);
    },
    loadedGraphNode(node) {
        if (NODE_TYPES.includes(nodeType(node))) setTimeout(() => setup(node), 50);
    },
    async beforeRegisterNodeDef(nodeTypeClass, nodeData) {
        if (!NODE_TYPES.includes(nodeData.name)) return;

        const onNodeCreated = nodeTypeClass.prototype.onNodeCreated;
        nodeTypeClass.prototype.onNodeCreated = function () {
            onNodeCreated?.apply(this, arguments);
            this.color = "#141416";
            this.bgcolor = "#19191c";
            setTimeout(() => setup(this), 20);
        };

        const onAdded = nodeTypeClass.prototype.onAdded;
        nodeTypeClass.prototype.onAdded = function () {
            onAdded?.apply(this, arguments);
            setTimeout(() => setup(this), 20);
        };

        const onConfigure = nodeTypeClass.prototype.onConfigure;
        nodeTypeClass.prototype.onConfigure = function () {
            const config = arguments[0];
            let values = nodeData.name !== SEEDREAM_OFFICIAL && Array.isArray(config?.widgets_values)
                ? [...config.widgets_values] : null;
            if (values && MODEL_MIGRATIONS[nodeData.name]?.[values[1]]) {
                values[1] = MODEL_MIGRATIONS[nodeData.name][values[1]];
            }
            if (values && ["文生图", "图生图"].includes(String(values[2]))) {
                values.splice(2, 1);
            }
            // 旧版在随机种后保存“额外参数JSON”；删除它，避免轮询参数整体错位。
            if (values && typeof values[9] === "string" && String(values[9]).trim().startsWith("{")) {
                values.splice(9, 1);
            }
            if (values) {
                const args = Array.from(arguments);
                args[0] = { ...config, widgets_values: values };
                onConfigure?.apply(this, args);
            } else {
                onConfigure?.apply(this, arguments);
            }
            setTimeout(() => setup(this), 50);
        };

        const onWidgetChanged = nodeTypeClass.prototype.onWidgetChanged;
        nodeTypeClass.prototype.onWidgetChanged = function () {
            const result = onWidgetChanged?.apply(this, arguments);
            refreshNode(this);
            return result;
        };

        const onConnectionsChange = nodeTypeClass.prototype.onConnectionsChange;
        nodeTypeClass.prototype.onConnectionsChange = function () {
            const result = onConnectionsChange?.apply(this, arguments);
            setTimeout(() => refreshNode(this), 0);
            return result;
        };

    },
});

console.log("[Dapao GPT Image 2 Allround UI] loaded");
