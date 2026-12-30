// Lightweight DOM-contract test, no browser necessary.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const html=fs.readFileSync(require('path').join(__dirname,'../overlay/index.html'),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
const elements={};
function element(){
 const e={style:{},children:[],className:'',textContent:'',append(...a){this.children.push(...a)},replaceChildren(){this.children=[]}};
 e.classList={add(v){if(!this.contains(v))e.className+=' '+v},remove(v){e.className=e.className.split(/\s+/).filter(x=>x!==v).join(' ')},contains(v){return e.className.split(/\s+/).includes(v)}};
 return e;
}
const document={getElementById(id){return elements[id]??=element()},body:element(),createElement:element,createTextNode(text){return {text}}};
const context=vm.createContext({document,location:{pathname:'/preview'},fetch:()=>new Promise(()=>{}),setTimeout:()=>0,clearTimeout(){},console});
vm.runInContext(script,context);
const settings={position:'bottom-left',size:100,theme:'neon',emotes:true};
const message={id:'a',user:'Test',color:'#abcdef',badges:'vip/1',text:'Привет <script> Kappa',emotes:'25:16-20'};
context.payload={version:1,settings,message};
vm.runInContext('draw(payload)',context);
assert(elements.bubble.classList.contains('on'));
assert.equal(elements.name.textContent,'Test');
assert(elements.msg.children.some(x=>x.text?.includes('<script>')));
assert.equal(elements.anchor.style.transform,'scale(1)');
context.payload={version:2,settings,message:null};
vm.runInContext('draw(payload)',context);
assert(!elements.bubble.classList.contains('on'));
console.log('Overlay JS contract: show, safe text, position and hide OK.');
