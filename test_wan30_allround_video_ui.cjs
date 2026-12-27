const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
let extension;
const opens = [];
const context = vm.createContext({
  app: { registerExtension(value) { extension = value; } },
  api: { addEventListener() {} }, console,
  window: { open(url) { opens.push(url); return {}; } },
  setTimeout(callback) { callback(); }, globalThis: {},
});
const source = fs.readFileSync("web/js/dapao_wan30_allround_video_ui.js", "utf8").replace(/^import .*;\r?$/gm, "");
vm.runInContext(source, context);
const widgetNames = ["🤖 模型", "🎛️ 生成模式"];
const node = {
  comfyClass: "DapaoWan30AllroundVideoNode", size: [480, 800],
  widgets: widgetNames.map(name => ({name, value: name === "🤖 模型" ? "wan3.0" : name === "🎛️ 生成模式" ? "文生视频" : "", computeSize(){return [220,24];}})),
  inputs: ["🎬 首帧图", "🏁 尾帧图", ...Array.from({length:10},(_,i)=>`🖼️ 参考图${i+1}`),
    ...Array.from({length:5},(_,i)=>`🎞️ 参考视频${i+1}`), ...Array.from({length:5},(_,i)=>`🎵 参考音频${i+1}`)].map(name=>({name})),
  addCustomWidget(value){this.widgets.push(value);}, computeSize(){return [430,700];},
  setSize(value){this.size=value;}, setDirtyCanvas(){},
};
extension.nodeCreated(node);
const input = name => node.inputs.find(x=>x.name===name);
const widget = name => node.widgets.find(x=>x.name===name);
assert.equal(input("🎬 首帧图").hidden, true);
widget("🎛️ 生成模式").value = "首尾帧生视频"; widget("🎛️ 生成模式").callback();
assert.equal(input("🎬 首帧图").hidden, false); assert.equal(input("🏁 尾帧图").hidden, false);
widget("🎛️ 生成模式").value = "多模态参考"; widget("🎛️ 生成模式").callback();
assert.equal(input("🖼️ 参考图10").hidden, false); assert.equal(input("🎵 参考音频5").hidden, false);
assert.equal(input("🎞️ 参考视频1").hidden, true);
widget("🤖 模型").value = "wan3.0-video"; widget("🤖 模型").callback();
assert.equal(input("🎞️ 参考视频5").hidden, true);
widget("🤖 模型").value = "wan3.0-video-official"; widget("🤖 模型").callback();
assert.equal(input("🎞️ 参考视频5").hidden, false);
const button = widget("👉点此注册API密钥👈");
const canvas = new Proxy({}, {get(target,key){return target[key] || (()=>{});}});
button.draw(canvas,node,900,100,40); assert.equal(button._area.width,464);
node.size[0]=620; button.draw(canvas,node,900,100,40); assert.equal(button._area.width,604);
for (const type of ["pointerdown","mousedown","click"]) assert.equal(button.mouse({type},[300,120],node),true);
assert.equal(opens.length,3); assert.ok(opens.every(x=>x==="https://api.dapaoai.com/sign-up?aff=vcOZ"));
extension.loadedGraphNode(node);
assert.equal(node.widgets.filter(x=>x.type==="DAPAO_WAN30_REGISTER").length,1);
assert.equal(node.widgets.filter(x=>x.type==="DAPAO_WAN30_PRICE").length,1);
function NodeType() {}
NodeType.prototype.onConfigure = function(config) { this.configured = config; };
extension.beforeRegisterNodeDef(NodeType, {name: "DapaoWan30AllroundVideoNode"});
const restored = new NodeType();
restored.onConfigure({widgets_values: ["key", "wan3.0", "文生视频", "prompt", "720P", "自适应", "5", true,
  "{}", "{}", 3600, 5, 180, false]});
assert.equal(restored.configured.widgets_values[8], 0);
assert.equal(restored.configured.widgets_values[9], "randomize");
assert.equal(restored.configured.widgets_values[10], 3600);
for (const retired of ["wan3.0-fast", "wan3.0-video"]) {
  const legacy = new NodeType();
  legacy.widgets = [{ name: "🤖 模型", value: "wan3.0" }];
  legacy.onConfigure({widgets_values: ["key", retired, "文生视频"]});
  assert.equal(legacy.widgets[0].value, retired);
}
console.log("Wan 3.0 UI checks passed.");

(async () => {
    const pending = [];
    context.clearTimeout = () => {};
    context.setTimeout = (fn) => fn();
    context.api.fetchApi = async (endpoint, request) => {
        assert.equal(endpoint, "/dapao/happywan-miaobi/quote");
        const form = JSON.parse(request.body);
        return new Promise(resolve => pending.push({ form, resolve }));
    };
    const low = {
        comfyClass: "DapaoHappyWanMiaobiVideo", addCustomWidget: node.addCustomWidget,
        setDirtyCanvas() {}, widgets: [
            {name:"玩法",value:"文生视频"}, {name:"分辨率",value:"720P"}, {name:"输出秒数",value:5},
        ]
    };
    extension.nodeCreated(low);
    low.widgets[2].value = 10;
    low.widgets[2].callback();
    assert.deepEqual(pending.map(task => task.form.seconds), [5, 10]);
    pending[1].resolve({ok:true, json:async()=>({total:4.05})});
    await new Promise(resolve=>setImmediate(resolve));
    pending[0].resolve({ok:true, json:async()=>({total:2.025})});
    await new Promise(resolve=>setImmediate(resolve));
    assert.match(low.__wan30Price.name, /4\.05/);
    const official = {comfyClass:"DapaoHappyWanVideo", widgets:[], addCustomWidget:node.addCustomWidget, setDirtyCanvas(){}};
    extension.nodeCreated(official);
    assert.match(official.__wan30Price.name, /标准版/);
    const prime = {comfyClass:"DapaoHappyWanPrimeVideo", widgets:[], addCustomWidget:node.addCustomWidget, setDirtyCanvas(){}};
    extension.nodeCreated(prime);
    assert.match(prime.__wan30Price.name, /Prime.*分别计费.*4K.*MP4/);
    for (const variant of [official, prime]) {
        const seconds = { name: "输出秒数", value: "5" };
        const mode = { name: "玩法", value: "文生视频" };
        variant.widgets.push(seconds, mode);
        extension.loadedGraphNode(variant);
        assert.match(variant.__wan30Price.name, /固定 5 秒/);
        seconds.value = "-1";
        seconds.callback();
        assert.match(variant.__wan30Price.name, /智能时长.*45 秒/);
        seconds.value = "12";
        mode.value = "视频编辑";
        mode.callback();
        assert.match(variant.__wan30Price.name, /视频编辑.*-1/);
        assert.equal(seconds.value, "12");
        mode.value = "文生视频";
        mode.callback();
        assert.match(variant.__wan30Price.name, /固定 12 秒/);
    }
    assert.equal(pending.length, 2);
    console.log("PASS Happywan editions and latest quote");
    const quotes = [];
    context.api.fetchApi = async (endpoint, request) => {
        assert.equal(endpoint, "/dapao/benefit-video/quote");
        const form = JSON.parse(request.body);
        quotes.push(form);
        return {ok: true, json: async () => ({total:form.video ? 26.999999 : 8.9999948})};
    };
    const clip = {
        comfyClass: "DapaoWan4BenefitVideo", addCustomWidget: node.addCustomWidget, setDirtyCanvas(){},
        inputs:[{name:"视频1",link:null}], widgets:[{name:"分辨率", value:"720P"},{name:"输出秒数", value:5}],
    };
    extension.nodeCreated(clip);
    await new Promise(resolve=>setImmediate(resolve));
    assert.match(clip.__wan30Price.name,/720P.*无视频参考.*¥9 .*条/);
    clip.inputs[0].link=0;
    clip.widgets[0].value="1080P";
    clip.widgets[0].callback();
    await new Promise(resolve=>setImmediate(resolve));
    assert.match(clip.__wan30Price.name,/1080P.*有视频参考.*¥27 .*条/);
    assert.deepEqual(quotes.map(q=>q.video),[false,true]);
    class Wan4 {
        onConfigure() { this.widgets[0].value = "720P"; }
    }
    await extension.beforeRegisterNodeDef(Wan4,{name:clip.comfyClass});
    const legacy = Object.assign(new Wan4(), {comfyClass:clip.comfyClass,
        addCustomWidget:node.addCustomWidget,setDirtyCanvas(){},inputs:[],
        widgets:[{name:"分辨率",value:"720P"},{name:"操作",value:"生成"},{name:"原任务ID",value:""}]});
    legacy.onConfigure({widgets_values:["","生成","boat","480P","16:9",5,17,"fixed"]});
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(legacy.widgets[0].value,"480P");
    assert.match(legacy.__wan30Price.name,/480P.*手动/);
    legacy.widgets[1].value="恢复原任务";
    legacy.widgets[1].callback();
    assert.match(legacy.__wan30Price.name,/只查询原任务/);
    assert.equal(quotes.length,2);
    console.log("PASS benefit resolution, retained legacy selection and recovery");

    const direct = [];
    context.api.fetchApi = async (endpoint, request) => {
        assert.equal(endpoint, "/dapao/direct-media/quote");
        const form = JSON.parse(request.body);
        direct.push(form);
        return {ok:true, json:async()=>({total: form.seconds ? 0.075 * form.seconds : 1.25})};
    };
    const muse = {
        comfyClass:"DapaoMuse2VideoNode", addCustomWidget:node.addCustomWidget, setDirtyCanvas(){},
        widgets:[{name:"输出秒数", value:5}, {name:"操作", value:"生成"}],
        inputs:[{name:"参考视频链接", link:0}],
    };
    extension.nodeCreated(muse);
    await new Promise(resolve => setImmediate(resolve));
    assert.ok(direct[0].video);
    assert.match(muse.__wan30Price.name,/720P.*5 秒.*¥0\.375/);
    muse.widgets[0].value = 60;
    muse.widgets[0].callback();
    await new Promise(resolve => setImmediate(resolve));
    assert.match(muse.__wan30Price.name,/60 秒.*¥4\.5/);
    const speech = {
        comfyClass:"DapaoSeedAudio15Node", addCustomWidget:node.addCustomWidget, setDirtyCanvas(){},
        widgets:[{name:"格式", value:"opus"}, {name:"操作", value:"仅报价"}],
    };
    extension.nodeCreated(speech);
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(direct[2], {node:"DapaoSeedAudio15Node", key:""});
    assert.match(speech.__wan30Price.name,/¥1\.25.*次.*Opus/);
    for (const media of [muse, speech]) {
        media.widgets[1].value = "恢复原任务";
        media.widgets[1].callback();
        assert.match(media.__wan30Price.name,/只查询原任务/);
        assert.equal(media.widgets.filter(w=>w.name==="👉点此注册API密钥👈").length,1);
    }
    assert.equal(direct.length,3);
    console.log("PASS Muse 2 and Seed Audio 1.5 amount and read-only recovery");
    const calls = [];
    context.api.fetchApi = async (endpoint, request) => {
        assert.equal(endpoint, "/dapao/direct-media/quote");
        const form = JSON.parse(request.body);
        calls.push(form);
        return { ok: true, json: async () => ({total: form.draft ? 5.0625062 : 1.3500036}) };
    };
    const kling = {
        comfyClass:"DapaoKling45VideoNode", addCustomWidget:node.addCustomWidget, setDirtyCanvas(){},
        widgets: Object.entries({"输出秒数":3,"分辨率":"480P","操作":"生成","模式":"文生或图生",
            "比例":"16:9","水印":false,"样片任务ID":"","原任务ID":"","提示词":"纸船"}).map(([name,value])=>({name,value})),
        inputs:[{name:"首帧",link:0},{name:"尾帧",link:null}],
    };
    const field = name => kling.widgets.find(w => w.name === name);
    extension.nodeCreated(kling);
    await new Promise(resolve => setImmediate(resolve));
    assert.match(kling.__wan30Price.name,/480P.*3 秒.*¥1\.35/);
    assert.equal(field("比例").disabled,true);
    field("模式").value = "样片转正片";
    field("样片任务ID").value = "task_original";
    field("模式").callback();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(calls.at(-1).draft, "task_original");
    assert.equal(kling.inputs[0].hidden,true);
    assert.equal(field("水印").disabled,false);
    assert.equal(field("输出秒数").disabled,true);
    assert.match(kling.__wan30Price.name,/样片转 1080P.*¥5\.0625/);
    field("操作").value = "恢复原任务";
    field("操作").callback();
    assert.equal(calls.length,2);
    assert.equal(field("原任务ID").disabled,false);
    assert.equal(field("水印").disabled,true);
    assert.match(kling.__wan30Price.name,/只查询原任务/);
    console.log("PASS Kling 4.5 frame, draft, quote and resume");
})().catch(error => { console.error(error); process.exitCode = 1; });
