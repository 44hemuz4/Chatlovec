// Deterministic DOM and animation timing contract without a browser.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const html=fs.readFileSync(require('path').join(__dirname,'../overlay/index.html'),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
const elements={},tasks=new Map();let now=0,id=0,request='';
function schedule(fn,ms){tasks.set(++id,{fn,at:now+ms});return id;}
function advance(ms){
 const end=now+ms;
 while(true){
  const next=[...tasks].filter(([,t])=>t.at<=end).sort((a,b)=>a[1].at-b[1].at)[0];
  if(!next)break;
  tasks.delete(next[0]);now=next[1].at;next[1].fn();
 }
 now=end;
}
function element(){
 const e={style:{},children:[],className:'',updates:0,append(...a){this.children.push(...a)},replaceChildren(...a){this.children=a;this.updates++}};
 let value='';Object.defineProperty(e,'textContent',{get(){return value},set(v){value=v;this.children=[]}});
 e.classList={add(v){if(!this.contains(v))e.className+=' '+v},remove(v){e.className=e.className.split(/\s+/).filter(x=>x!==v).join(' ')},contains(v){return e.className.split(/\s+/).includes(v)}};
 return e;
}
const document={getElementById(id){return elements[id]??=element()},body:element(),createElement:element,createTextNode(text){return {text}}};
const context=vm.createContext({document,location:{pathname:'/preview'},fetch:url=>{request=url;return new Promise(()=>{})},setTimeout:schedule,clearTimeout:i=>tasks.delete(i),requestAnimationFrame:fn=>schedule(fn,16),cancelAnimationFrame:i=>tasks.delete(i),console});
vm.runInContext(script,context);
assert.equal(request,'/state?since=-1&wait=3');
const settings={position:'bottom-left',size:100,theme:'neon',emotes:true};
const message={id:'a',user:'Test',color:'#abcdef',badges:'vip/1',text:'Привет <script> Kappa',emotes:'25:16-20'};
function draw(version,message,s=settings){context.payload={version,settings:s,message};vm.runInContext('draw(payload)',context);}
const on=()=>elements.bubble.classList.contains('on');
draw(1,message);assert(!on());advance(32);assert(on());
assert.equal(elements.name.textContent,'Test');
assert(elements.msg.children.some(x=>x.text?.includes('<script>')));
assert.equal(elements.anchor.style.transform,'scale(1)');
const updates=elements.msg.updates;
draw(2,message,{...settings,size:90});assert(on());assert.equal(elements.msg.updates,updates);
assert.equal(elements.anchor.style.transform,'scale(0.9)');
draw(3,{...message,id:'b',user:'Next'});assert(!on());assert.equal(elements.name.textContent,'Test');
advance(90);draw(4,{...message,id:'c',user:'Latest'});advance(89);assert.equal(elements.name.textContent,'Test');
advance(1);assert.equal(elements.name.textContent,'Latest');assert(!on());
advance(32);assert(on());
draw(5,null);assert(!on());advance(180);assert(!on());
assert.equal(elements.msg.children.length,0);assert.equal(elements.name.textContent,"");
draw(6,message);draw(7,null);advance(32);assert(!on());
assert(html.includes('prefers-reduced-motion'));
console.log('Overlay: safe text, long polling, stable content, fade-out before replacement, latest message and cancellation OK.');
