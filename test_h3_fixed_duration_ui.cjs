const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
test('H3 prices fixed duration and keeps old requests visibly invalid without silent upcharge',async()=>{
 let extension;
 const node={comfyClass:'DapaoMinimaxH3AllroundVideoNode',inputs:[],size:[480,100],widgets:[{name:'⏱️ 时长(秒)',value:5},{name:'🧩 分辨率',value:'720P'},{name:'🆔 继续任务ID',value:''}],addCustomWidget(w){this.widgets.push(w);},setDirtyCanvas(){}};
 const app={graph:{_nodes:[node]},registerExtension(e){extension=e;}};
 const code=fs.readFileSync(__dirname+'/web/js/dapao_minimax_h3_ui.js','utf8').replace(/^import .*\r?\n/,'');
 vm.runInNewContext(code,{app,fetch:async()=>({json:async()=>({rates:{'720P':.075,'1080P':.135}})}),setTimeout:fn=>fn()});
 await extension.setup();extension.nodeCreated(node);
 assert.match(node.__h3Price,/旧短时长请求将被拒绝/);
 assert.equal(node.widgets[0].value,5);
 node.widgets[0].value=15;node.widgets[0].callback();assert.match(node.__h3Price,/1\.125/);
 node.widgets[1].value='1080P';node.widgets[1].callback();assert.match(node.__h3Price,/2\.025/);
 assert.match(node.__h3Contract,/比例不保证/);
 node.widgets[0].value=5;node.widgets[2].value='task_old';node.widgets[2].callback();assert.match(node.__h3Price,/不发起新生成/);
});
