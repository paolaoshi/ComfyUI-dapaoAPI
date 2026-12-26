const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
let ext;
const timers = new Set();
const requests = [];
const context = vm.createContext({
    app: { registerExtension(value) { ext = value; } },
    api: { fetchApi(path, request) {
        return new Promise(resolve => requests.push({ path, body: JSON.parse(request.body), reply(price) {
            resolve({ ok: true, json: async () => price });
        }}));
    }},
    console, window: {}, setTimeout(fn, delay) {
        if (delay === 350) timers.add(fn); else fn();
        return fn;
    },
    clearTimeout(fn) { timers.delete(fn); },
});
vm.runInContext(fs.readFileSync("web/js/dapao_gpt_image_2_allround_ui.js", "utf8").replace(/^import .*;\r?$/gm, ""), context);
const initial = {
    "🔑 API密钥": "fake", "🤖 模型": "seedream-5.5-official", "操作": "生成", "原任务ID": "",
    "玩法": "生图与编辑", "📝 提示词": "private", "🧩 清晰度": "1K", "📐 图片尺寸/比例": "自动",
    "宽度": 3840, "高度": 2160, "背景": "auto", "图像格式": "png", "拆层清晰度": "auto",
    "最多输出张数": 4, "文字识别": false, "水印": false, "仅报价参考图张数": 0,
};
const node = {
    comfyClass: "DapaoSeedream55OfficialImageNode", size: [460, 560],
    widgets: Object.entries(initial).map(([name, value]) => ({name, value})),
    inputs: [{name: "🖼️ 图像10", link: null}, {name: "🖼️ 图像1", link: null}],
    addCustomWidget(widget) { this.widgets.push(widget); },
    computeSize() { return [460, 560]; }, setSize(size) { this.size = size; }, setDirtyCanvas() {},
};
function find(name) { return node.widgets.find(item => item.name === name); }
function set(name, value) { const item = find(name); item.value = value; item.callback(); }
function flush() {
    assert.equal(timers.size, 1);
    const timer = Array.from(timers)[0];
    timers.delete(timer);
    return timer();
}
async function main() {
    ext.nodeCreated(node);
    ext.loadedGraphNode(node);
    assert.equal(node.widgets.filter(item => item.name === "👉点此注册API密钥👈").length, 1);
    assert.equal(node.widgets.filter(item => item.type === "DAPAO_IMAGE_PRICE").length, 1);
    assert.equal(find("最多输出张数").hidden, true);
    assert.equal(find("宽度").hidden, true);
    const first = flush();
    assert.equal(requests[0].path, "/dapao/seedream55-official/quote");
    assert.equal(requests[0].body.references, 0);
    assert.equal("📝 提示词" in requests[0].body, false);
    node.inputs[0].link = 0;
    set("🧩 清晰度", "自定义像素");
    assert.equal(find("宽度").hidden, false);
    assert.equal(find("📐 图片尺寸/比例").hidden, true);
    const second = flush();
    assert.equal(requests[1].body.references, 1);
    assert.equal(requests[1].body["宽度"], 3840);
    requests[1].reply({mode:"amount",currency:"CNY",total:0.28986});
    await second;
    requests[0].reply({mode:"amount",currency:"CNY",total:0.1});
    await first;
    assert.match(node.__seedreamPrice.name, /0\.2899/);
    set("玩法", "图层拆分");
    assert.equal(find("宽度").hidden, true);
    assert.equal(find("背景").hidden, true);
    assert.equal(find("文字识别").hidden, false);
    const third = flush();
    requests[2].reply({mode:"range",currency:"CNY",min_total:.1,max_total:.9});
    await third;
    assert.match(node.__seedreamPrice.name,/¥0\.1–¥0\.9/);
    node.inputs[1].link = 7;
    set("最多输出张数", 6);
    assert.equal(timers.size, 0);
    assert.match(node.__seedreamPrice.name,/需要接入/);
    set("操作", "仅报价");
    const fourth = flush();
    assert.equal(requests[3].body.references, 1);
    requests[3].reply({mode:"range",currency:"CNY",min_total:0,max_total:0});
    await fourth;
    assert.match(node.__seedreamPrice.name, /暂无报价/);
    set("玩法", "生图与编辑");
    set("仅报价参考图张数", 10);
    const fifth = flush();
    assert.equal(requests[4].body.references, 10);
    set("操作", "恢复原任务");
    requests[4].reply({mode:"amount",currency:"CNY",total:.3});
    await fifth;
    assert.equal(timers.size, 0);
    assert.match(node.__seedreamPrice.name, /只查询原任务/);
    assert.equal(find("原任务ID").hidden, false);
    console.log("PASS Seedream 5.5 official shared UI, price changes, reference count, stale response and resume");
}
main().catch(err => { console.error(err); process.exitCode = 1; });
