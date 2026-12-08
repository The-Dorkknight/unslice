// Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
// Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
// pyworker.js: Unslice's Python, run in this browser tab with Pyodide (github.io page). It loads once, then runs one
// job at a time: the file is written into Pyodide's in-memory disk, app/runweb.py runs Unslice with no_step, and every
// file the job made is sent back to the page. Nothing leaves the computer.
const PYODIDE='https://cdn.jsdelivr.net/pyodide/v0.26.4/full/';
importScripts(PYODIDE+'pyodide.js');
let py=null,booting=null,busy=Promise.resolve();
function post(id,type,extra){self.postMessage(Object.assign({id,type},extra||{}))}
async function boot(id){
  if(py)return py;
  if(!booting)booting=(async()=>{
    post(id,'log',{text:'Loading Python for the browser (about 40 MB the first time, then cached)…'});
    const p=await loadPyodide({indexURL:PYODIDE});
    post(id,'log',{text:'Loading numpy, scipy, shapely and OpenCV…'});
    await p.loadPackage(['numpy','scipy','shapely','opencv-python']);
    const list=await (await fetch('py/files.json')).json();
    for(const f of list){const t=await (await fetch('py/'+f)).text();const d='/unslice/'+f.split('/').slice(0,-1).join('/');
      p.FS.mkdirTree(d);p.FS.writeFile('/unslice/'+f,t)}
    p.runPython("import sys; sys.path[:0]=['/unslice/app','/unslice/plugins','/unslice/app/shim']");
    py=p;return p})();
  return booting}
self.onmessage=e=>{const d=e.data;if(d.type!=='run')return;
  busy=busy.then(()=>runJob(d)).catch(err=>post(d.id,'error',{error:String(err&&err.message||err)}))};
async function runJob(d){
  const p=await boot(d.id);post(d.id,'start');
  const dir='/in/'+d.id;p.FS.mkdirTree(dir);const src=dir+'/'+d.name.replace(/[\/\\]/g,'_');
  p.FS.writeFile(src,new Uint8Array(d.data));
  const log=t=>post(d.id,'log',{text:String(t)}),prog=f=>post(d.id,'progress',{value:Number(f)});
  p.globals.set('js_log',log);p.globals.set('js_prog',prog);p.globals.set('js_src',src);p.globals.set('js_params',JSON.stringify(d.params||{}));
  const res=JSON.parse(p.runPython("import runweb; runweb.run(js_src, js_params, '/out', js_log, js_prog)"));
  if(!res.ok){post(d.id,'error',{error:res.error});return}
  const files=res.files.map(n=>({name:n,data:p.FS.readFile(res.dir+'/'+n).buffer}));
  for(const n of res.files)try{p.FS.unlink(res.dir+'/'+n)}catch(_){}
  try{p.FS.unlink(src)}catch(_){}
  self.postMessage({id:d.id,type:'done',summary:res.summary,main:res.main,files},files.map(f=>f.data))}
