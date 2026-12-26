import { app } from "../../../scripts/app.js";
const TYPE = "DapaoMinimaxH3AllroundVideoNode";
const REGISTER = "👉点此注册API密钥👈";
let prices = null;
// Only accept the documented price-expression shape; never execute server expressions.
async function loadPrices() {
    try {
        const data = await fetch("/dapao/minimax-h3/pricing").then(r => r.json());
        prices = data.group === "default" ? data.rates : null;
    } catch { prices = null; }
    app.graph?._nodes?.filter(n => n.comfyClass === TYPE).forEach(refresh);
}
function refresh(node) {
    if (!node.widgets) return;
    const get = name => node.widgets.find(w => w.name === name)?.value;
    const counts = ["🖼️ 参考图", "🎞️ 参考视频", "🎵 参考音频"].map(prefix =>
        node.inputs?.filter(i => i.name.startsWith(prefix) && i.link != null).length || 0);
    const resume = Boolean(String(get("🆔 继续任务ID") || "").trim());
    const model = get("🤖 模型");
    const band = String(get("🧩 分辨率") || "").trim().toUpperCase();
    const seconds = Number(get("⏱️ 时长(秒)"));
    const mode = get("🖼️ 用图方式") || "参考图";
    const tariff = prices?.[model];
    const rate = tariff?.[band];
    const extra = tariff?.extraImage || 0;
    const [images, videos, audios] = counts;
    const money = n => "¥" + Number(n.toFixed(4)).toFixed(4).replace(/0{1,2}$/, "");
    node.__h3Status = resume ? "继续原任务 · 仅查询并保存" :
        `已连接 ${images} 路图 / ${videos} 视频 / ${audios} 音频，批次逐张计数`;
    node.__h3Contract = "4–15 秒 · 参考视频另计输入时长，首尾帧自适应画幅";
    if (resume) {
        node.__h3Price = "💰 不发起新生成，按原任务查询";
    } else if (!["768P", "2K"].includes(band)) {
        node.__h3Price = "旧规格已停止使用，请重新选择 768P 或 2K 并核实报价";
    } else if (!Number.isInteger(seconds) || seconds < 4 || seconds > 15) {
        node.__h3Price = "请将输出时长设为 4–15 整数秒";
    } else if ((mode !== "参考图" && (!images || videos || audios || (mode === "首帧" && images > 1) || images > 2))
        || (!images && !videos && (audios || get("📐 视频比例") === "adaptive"))) {
        node.__h3Price = "请检查首尾帧、参考素材和画面比例是否符合所选模式";
    } else if (!(rate > 0 && Number.isFinite(rate))) {
        node.__h3Price = "暂未取得该模型的有效实时价格，请刷新后核价";
    } else {
        const base = seconds * rate;
        const minExtra = Math.max(0, images - 5) * extra;
        const maxExtra = images && mode === "参考图" ? 4 * extra : 0;
        const low = base + minExtra + videos * 2 * rate;
        const high = base + maxExtra + (videos ? 15 * rate : 0);
        const price = high > low ? money(low) + "–" + money(high) : money(low);
        const note = [];
        if (videos) note.push("含参考视频 2–15 秒/段，合计≤15秒");
        if (extra && images && mode === "参考图") note.push("第6张起每张 " + money(extra));
        if (note.length) node.__h3Contract = note.join(" · ");
        node.__h3Price = `💰 标准分组 ${money(rate)}/秒 · 输出 ${seconds} 秒 · 预计 ${price}`;
    }
    if (node.computeSize) {const size=node.computeSize();node.setSize([Math.max(480,node.size?.[0]||0,size[0]),size[1]]);}
    node.setDirtyCanvas?.(true,true);
}
function setup(node) {
    if (!node.widgets || node.__h3Setup) {refresh(node);return;}
    node.__h3Setup = true;
    for (const name of ["__h3Status","__h3Contract","__h3Price"]) node.addCustomWidget({name, type:"H3_LABEL",serialize:false,
        computeSize(){return [460,24];}, draw(ctx,n,width,y){ctx.save();ctx.fillStyle="#d8bd89";ctx.font="12px sans-serif";ctx.textAlign="center";ctx.fillText(n[name]||"",n.size[0]/2,y+16);ctx.restore();}});
    node.addCustomWidget({name:REGISTER,type:"H3_REGISTER",serialize:false,computeSize(){return [220,38];},
        draw(ctx,n,width,y,height){const w=n.size[0];this.area=[8,y+3,w-16,32];ctx.save();ctx.fillStyle="#a96b1b";ctx.beginPath();ctx.roundRect(8,y+3,w-16,32,8);ctx.fill();ctx.fillStyle="#fff7df";ctx.font="bold 13px sans-serif";ctx.textAlign="center";ctx.fillText(REGISTER,w/2,y+24);ctx.restore();},
        mouse(e,pos){const a=this.area;if(a&&["pointerdown","mousedown","click"].includes(e.type)&&pos[0]>=a[0]&&pos[0]<=a[0]+a[2]&&pos[1]>=a[1]&&pos[1]<=a[1]+a[3]){window.open("https://api.dapaoai.com/sign-up?aff=vcOZ","_blank","noopener,noreferrer");return true;}return false;}});
    for(const w of node.widgets){const original=w.callback;w.callback=function(){const r=original?.apply(this,arguments);refresh(node);return r;};}
    refresh(node);
}
app.registerExtension({name:"Dapao.MinimaxH3.UI",setup:loadPrices,
    nodeCreated(n){if(n.comfyClass===TYPE)setTimeout(()=>setup(n),20);},
    loadedGraphNode(n){if(n.comfyClass===TYPE)setTimeout(()=>setup(n),20);},
    async beforeRegisterNodeDef(cls,data){if(data.name!==TYPE)return;
        const configure = cls.prototype.configure;
        if (configure) cls.prototype.configure = function (info) {
            const saved = info?.widgets_values;
            // Retired 720P/1080P workflows stored a sound switch before the seed.
            if (!Array.isArray(saved) || typeof saved[6] !== "boolean") return configure.call(this, info);
            const values = [...saved];
            values.splice(6, 1);
            const result = configure.call(this, { ...info, widgets_values: values });
            const resolution = this.widgets?.find(w => w.name === "🧩 分辨率");
            if (resolution) resolution.value = saved[3];
            refresh(this);
            return result;
        };
        for(const key of ["onConfigure","onConnectionsChange"]){const orig=cls.prototype[key];cls.prototype[key]=function(){const r=orig?.apply(this,arguments);setTimeout(()=>setup(this),20);return r;};}
    }
});
