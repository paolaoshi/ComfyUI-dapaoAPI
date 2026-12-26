const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
test('H3 keeps legacy resolution invalid, prices both metered models and restores tasks',async()=>{
 let extension;
 const node={comfyClass:'DapaoMinimaxH3AllroundVideoNode',inputs:[],size:[480,100],widgets:[{name:'⏱️ 时长(秒)',value:5},{name:'🧩 分辨率',value:'720P'},{name:'🆔 继续任务ID',value:''},{name:'🤖 模型',value:'MiniMax-H3'}],addCustomWidget(w){this.widgets.push(w);},setDirtyCanvas(){}};
 const app={graph:{_nodes:[node]},registerExtension(e){extension=e;}};
 const code=fs.readFileSync(__dirname+'/web/js/dapao_minimax_h3_ui.js','utf8').replace(/^import .*\r?\n/,'');
 vm.runInNewContext(code,{app,fetch:async()=>({json:async()=>({group:'default',rates:{'MiniMax-H3':{'768P':.70,'2K':.99,extraImage:0},'minimax-h3-miaobi':{'768P':.1875,'2K':.3,extraImage:.075}}})}),setTimeout:fn=>fn()});
 await extension.setup();extension.nodeCreated(node);
 assert.match(node.__h3Price,/请重新选择/);
 const change=(i,v)=>{node.widgets[i].value=v;node.widgets[i].callback();};
 change(0,4); change(1,' 768p '); assert.match(node.__h3Price,/¥2\.80/);
 change(1,'2K'); assert.match(node.__h3Price,/¥3\.96/);
 change(1,'2k'); assert.match(node.__h3Price,/¥3\.96/);
 node.inputs=[{name:'🎞️ 参考视频1',link:1}]; change(1,'2K');
 assert.match(node.__h3Price,/¥5\.94–¥18\.81/);
 node.inputs=[]; change(3,'minimax-h3-miaobi'); assert.match(node.__h3Price,/¥1\.20/);
 change(1,'768P'); change(0,5); assert.match(node.__h3Price,/¥0\.9375/);
 node.inputs=Array.from({length:6},(_,i)=>({name:'🖼️ 参考图'+i,link:i+1})); change(0,4);
 assert.match(node.__h3Price,/¥0\.825–¥1\.05/);
 change(0,16);assert.match(node.__h3Price,/整数秒/);
 change(2,'task_old');assert.match(node.__h3Price,/不发起新生成/);
 class Legacy { configure(info){this.saved=info.widgets_values;} }
 await extension.beforeRegisterNodeDef(Legacy,{name:node.comfyClass});
 const old=new Legacy();old.widgets=node.widgets;change(2,'');old.inputs=[];
 old.configure({widgets_values:['','minimax-h3-miaobi','提示词','1080P','16:9',15,true,42,'fixed','job_old',3600,5,180]});
 assert.equal(old.saved[6],42);assert.equal(old.saved[8],'job_old');
 assert.equal(old.widgets[1].value,'1080P'); assert.match(old.__h3Price,/请重新选择/);
});
