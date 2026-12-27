import { app } from "../../scripts/app.js";

// Each pack is self-contained. Scope by the registered module, never by a title substring.
const PACK = "ComfyUI-dapaoAPI";
const HOME = "https://dapaoai.com/";
const buttonName = "dapao_home";
const owned = new WeakSet();
const symbol = new Path2D("M3 8.2 10 2.8 17 8.2V16Q17 17 16 17H12V11H8V17H4Q3 17 3 16Z");
function attach(node) {
    if (!node.addTitleButton || node.title_buttons?.some(b => b.name === buttonName)) return;
    const button = node.addTitleButton({name:buttonName, text:" ", height:20, xOffset:-4, yOffset:0});
    if (!button) return;
    button.getWidth = () => button.visible ? 24 : 0;
    const draw = button.draw;
    button.draw = function(ctx, x, y) {
        if (!this.visible) return;
        // The native draw function updates the click target in node-local coordinates.
        draw.call(this, ctx, x, y);
        ctx.save();
        ctx.translate(x + this.xOffset + 12, y + this.yOffset + this.height/2);
        ctx.scale(.86,.86); ctx.translate(-10,-10);
        ctx.lineWidth = 1.75;
        ctx.lineCap = ctx.lineJoin = "round";
        ctx.fillStyle = "rgba(70,127,141,.22)";
        ctx.strokeStyle = "rgba(165,209,217,.88)";
        ctx.fill(symbol); ctx.stroke(symbol);
        ctx.restore();
    };
    const prev = node.onTitleButtonClick;
    node.onTitleButtonClick = function(b, ...args) {
        if (b === button) {
            window.open(HOME, "_blank", "noopener,noreferrer");
            return;
        }
        return prev?.call(this,b,...args);
    };
}
app.registerExtension({
    name: "dapao.home." + PACK,
    beforeRegisterNodeDef(Type, def) {
        if (def.python_module?.split(".").at(-1)?.toLowerCase() === PACK.toLowerCase()) owned.add(Type);
    },
    nodeCreated(node) {
        if (owned.has(node.constructor)) attach(node);
    }
});
