// Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
// Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
// host.js: the few page helpers Unslice's tab (plugins/unslice/ui/tab.js) expects from whatever shows it. Inside Twoo
// STEP CAD Toolbox the toolbox's own page provides them; here they are provided for Unslice on its own, with two
// back ends: 'local' (the standalone app's server, server.py) and 'browser' (github.io: Python runs in this browser
// tab through Pyodide, in a worker, and nothing is uploaded anywhere).
const H=window.UNSLICE_HOST||{backend:'local'};
const $=id=>document.getElementById(id);
const sel={},UPLOADED={},RUN={};
const KIND_TAB={unslice:'unslice'},KIND_NAME={unslice:'unslice'},NO_ORIG=['unslice'],NO_PREVIEW=['unslice'];  // no 3D viewer here
window.TABS=['unslice'];
function esc(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
async function api(path,body){return BACKEND.api(path,body)}

// ---- the local app: plain requests to server.py
const LocalBackend={
  async api(path,body){const r=await fetch(path,{method:body===undefined?'GET':'POST',headers:{'X-Token':TOKEN,'Content-Type':'application/json'},
    body:body===undefined?undefined:JSON.stringify(body)});const j=await r.json();if(!r.ok)throw new Error(j.error||('HTTP '+r.status));return j},
  async upload(file){const r=await fetch('/api/upload?name='+encodeURIComponent(file.name),{method:'POST',headers:{'X-Token':TOKEN},body:file});
    const j=await r.json();if(!r.ok)throw new Error(j.error||'upload failed');return j.file},
  reveal(jid){return this.api('/api/reveal',{job:jid})}};

// ---- the browser: a Pyodide worker runs the same Python (docs/app/py/), files stay in this tab
const BrowserBackend={files:{},jobs:{},worker:null,ready:null,seq:0,
  boot(){if(this.worker)return;this.worker=new Worker('pyworker.js');this.worker.onmessage=e=>this.msg(e.data);
    this.worker.onerror=e=>{for(const j of Object.values(this.jobs))if(j.state==='running'||j.state==='queued'){j.state='error';j.error='The Python worker stopped: '+(e.message||'out of memory?')}}},
  msg(d){const j=this.jobs[d.id];if(!j)return;
    if(d.type==='log')j.log.push(...String(d.text).split('\n'));
    else if(d.type==='progress')j.progress=Math.max(j.progress,d.value);
    else if(d.type==='start'){j.state='running';j.started=Date.now()}
    else if(d.type==='done'){j.state='done';j.progress=1;j.summary=d.summary||'';j.main=d.main;
      j.files=d.files.map(f=>({name:f.name,url:URL.createObjectURL(new Blob([f.data])),blob:new Blob([f.data])}))}
    else if(d.type==='error'){j.state='error';j.error=d.error}},
  async upload(file){const id='f'+(++this.seq);this.files[id]=file;this.boot();return id},
  async api(path,body){
    if(path==='/api/run'){const f=this.files[body.file];if(!f)throw new Error('Choose the file again');this.boot();
      const id='j'+(++this.seq),buf=await f.arrayBuffer();
      this.jobs[id]={state:'queued',progress:0,log:[],summary:'',error:'',files:[],started:null};
      this.worker.postMessage({type:'run',id,name:f.name,data:buf,params:Object.assign({},body.params,{no_step:true})},[buf]);return{job:id}}
    let m=path.match(/^\/api\/job\/([^?]+)(?:\?since=(\d+))?/);
    if(m){const j=this.jobs[m[1]];if(!j)throw new Error('no such job');const since=+(m[2]||0);
      return{state:j.state,progress:j.progress,log:j.log.slice(since),next:j.log.length,summary:j.summary,error:j.error,
        files:j.files.map(f=>({name:f.name,url:f.url})),running_s:j.started&&j.state==='running'?(Date.now()-j.started)/1000:null}}
    if(path==='/api/cancel'){const j=this.jobs[body.job];if(j&&(j.state==='running'||j.state==='queued')){j.state='cancelled';
      this.worker.terminate();this.worker=null;this.boot()}return{ok:true}}
    throw new Error('not available in the browser: '+path)},
  download(jid){const j=this.jobs[jid];const f=j&&j.files.find(x=>x.name===j.main);return f?f.blob:null}};
const BACKEND=H.backend==='browser'?BrowserBackend:LocalBackend;
if(H.backend==='browser'){const real=window.fetch.bind(window);   // the tab reads a body list with fetch('/api/download/<job>')
  window.fetch=(u,o)=>{const m=String(u).match(/^\/api\/download\/([^?]+)/);if(!m)return real(u,o);
    const b=BrowserBackend.download(m[1]);return Promise.resolve(b?new Response(b):new Response('{"error":"not ready"}',{status:404}))}}

// ---- the drop zone, starting a job and watching it (as the toolbox's page does, much simplified)
function hookDrop(which,accept){const d=$('d-'+which),p=$('pick');
  d.addEventListener('click',()=>{p.accept=accept;p.value='';p.onchange=()=>{if(p.files[0])upload(which,p.files[0])};p.click()});
  d.addEventListener('dragover',e=>{e.preventDefault();d.classList.add('over')});
  d.addEventListener('dragleave',()=>d.classList.remove('over'));
  d.addEventListener('drop',e=>{e.preventDefault();d.classList.remove('over');const f=e.dataTransfer.files[0];if(f)upload(which,f)})}
async function upload(which,file){const d=$('d-'+which),keep=d.innerHTML;d.innerHTML='<b>Reading '+esc(file.name)+'…</b>';
  try{sel[which]=await BACKEND.upload(file);d.innerHTML='<b>'+esc(file.name)+'</b> ('+(file.size/1048576).toFixed(1)+' MB)<br><span class="hint">click or drop to choose another</span>';
    d.classList.add('has');const fl=$('f-'+which);if(fl)fl.textContent=file.name;$('b-'+which).disabled=false;if(UPLOADED[which])UPLOADED[which]()}
  catch(e){d.innerHTML=keep;alertLine(which,e.message)}}
function alertLine(which,t){const l=$('log-'+which);if(l)l.textContent=t}
async function start(which,kind,params){const b=$('b-'+which);b.disabled=true;const r=$('res-'+which);r.style.display='none';r.className='result';
  $('log-'+which).textContent='';$('bar-'+which).style.width='0';
  try{const j=await api('/api/run',{kind,file:sel[which],params});RUN[which]=j.job;watch(which,j.job)}
  catch(e){alertLine(which,e.message);b.disabled=false}}
async function cancelJob(which){const jid=RUN[which];if(jid)try{await api('/api/cancel',{job:jid})}catch(e){}}
function watch(which,jid){let since=0;const log=$('log-'+which),bar=$('bar-'+which),al=$('al-'+which),res=$('res-'+which),x=$('x-'+which);
  x.classList.remove('hide');
  const poll=async()=>{let j;try{j=await api('/api/job/'+jid+'?since='+since)}catch(e){al.textContent=e.message;setTimeout(poll,1500);return}
    if(j.log.length){log.textContent+=(log.textContent?'\n':'')+j.log.join('\n');log.scrollTop=log.scrollHeight}since=j.next;
    bar.style.width=Math.round(100*j.progress)+'%';
    al.textContent=j.state==='queued'?'Waiting for the job before it…':j.state==='running'?('Working… '+Math.round(j.running_s||0)+' s'+(H.backend==='browser'?' (in this browser tab: keep it open)':'')):'';
    if(j.state==='done'||j.state==='error'||j.state==='cancelled'){x.classList.add('hide');$('b-'+which).disabled=!sel[which];al.textContent='';RUN[which]=null;
      res.style.display='block';
      if(j.state==='done'){res.className='result';const files=j.files.map(f=>'<li><a href="'+esc(f.url)+'" download="'+esc(f.name)+'">'+esc(f.name)+'</a></li>').join('');
        res.innerHTML='<b>Done.</b> '+esc(j.summary||'').replace(/\n/g,'<br>')+(files?'<ul>'+files+'</ul>':'')+
          (H.backend==='local'?'<button class="btn2" style="margin-top:8px" onclick="LocalBackend.reveal(\''+jid+'\')">Open the folder</button> <span class="hint">'+esc(j.folder||'')+'</span>':
           '<p class="hint">Click a file to save it. Nothing left this computer.</p>')}
      else{res.className='result err';res.innerHTML=j.state==='cancelled'?'<b>Cancelled.</b>':'<b>Failed:</b> '+esc(j.error||'')}
      return}
    setTimeout(poll,400)};poll()}

// ---- the small pictures on the Bodies card: triangles (float32 xyz x 3, base64) seen from the front left, shaded
function bpThumb(cv,b64){const s=atob(b64),u=new Uint8Array(s.length);for(let i=0;i<s.length;i++)u[i]=s.charCodeAt(i);
  const T=new Float32Array(u.buffer),n=T.length/9,W=cv.width,Hh=cv.height,c=cv.getContext('2d');c.clearRect(0,0,W,Hh);if(!n)return;
  const ca=Math.cos(-0.6),sa=Math.sin(-0.6),cb=Math.cos(-1.0),sb=Math.sin(-1.0),P=new Float32Array(T.length);
  for(let i=0;i<T.length;i+=3){const x=T[i],y=T[i+1],z=T[i+2],x1=x*ca-y*sa,y1=x*sa+y*ca;P[i]=x1;P[i+1]=y1*sb+z*cb;P[i+2]=y1*cb-z*sb}
  let a=1e9,b=-1e9,d=1e9,e=-1e9;for(let i=0;i<P.length;i+=3){a=Math.min(a,P[i]);b=Math.max(b,P[i]);d=Math.min(d,P[i+1]);e=Math.max(e,P[i+1])}
  const k=0.9*Math.min(W/((b-a)||1),Hh/((e-d)||1)),ox=W/2-k*(a+b)/2,oy=Hh/2+k*(d+e)/2,order=[];
  for(let t=0;t<n;t++){const o=t*9;order.push([(P[o+2]+P[o+5]+P[o+8])/3,t])}order.sort((p,q)=>q[0]-p[0]);
  for(const[,t]of order){const o=t*9,ux=P[o+3]-P[o],uy=P[o+4]-P[o+1],uz=P[o+5]-P[o+2],vx=P[o+6]-P[o],vy=P[o+7]-P[o+1],vz=P[o+8]-P[o+2];
    const nx=uy*vz-uz*vy,ny=uz*vx-ux*vz,nz=ux*vy-uy*vx,l=Math.hypot(nx,ny,nz)||1,v=Math.max(0.3,Math.min(1,0.45+0.55*Math.abs((nx*0.3+ny*0.6-nz*0.7)/l)));
    c.fillStyle=c.strokeStyle='rgb('+Math.round(70*v)+','+Math.round(120*v)+','+Math.round(215*v)+')';c.lineWidth=0.6;c.beginPath();
    c.moveTo(ox+k*P[o],oy-k*P[o+1]);c.lineTo(ox+k*P[o+3],oy-k*P[o+4]);c.lineTo(ox+k*P[o+6],oy-k*P[o+7]);c.closePath();c.fill();c.stroke()}}

// ---- Quit, as the toolbox has it: stops the app (and any job); the page says so
async function quitApp(){try{await api('/api/quit',{})}catch(e){}
  document.body.innerHTML='<main><div class="card"><h2>Unslice has stopped</h2><p>You can close this tab. Start it again from its folder (Unslice-App-…).</p></div></main>'}

// ---- what this copy can do, said once at the top
function hostReady(){const chips=$('host-chips'),sub=$('host-sub'),note=$('host-note');const chip=(t,c)=>'<span class="chip '+(c||'')+'">'+esc(t)+'</span>';
  if(H.backend==='browser'){sub.textContent='Running in your browser: your file stays on this computer.';
    chips.innerHTML=chip('In the browser','ok')+chip('No STEP here: STL, drawings, body lists','warn');
    note.innerHTML='First use downloads Python for the browser (about 40 MB, then cached). Big files are slower here than in the app. For a <b>STEP</b>, use the <a href="https://github.com/The-Dorkknight/unslice#readme">app or the Twoo STEP CAD Toolbox plug-in</a>.';note.classList.remove('hide')}
  else{sub.textContent=H.out?'Files are saved in '+H.out:'';$('host-quit').classList.remove('hide');
    chips.innerHTML=chip('On this computer','ok')+(H.engine?chip('STEP engine: '+H.engine,'ok'):chip('No STEP engine: STL, drawings, body lists','warn'));
    if(!H.engine){note.innerHTML='For a <b>STEP</b>, put the <a href="https://github.com/The-Dorkknight/twoo-step-cad-toolbox">Twoo STEP CAD Toolbox</a> folder next to this one (and start it once, so it sets itself up), then start Unslice again. Everything else works now.';note.classList.remove('hide')}}
  if(H.backend!=='local'||!H.engine){const s=$('us-opt-print');if(s){const h=document.createElement('p');h.className='hint';
    h.textContent='Without a STEP engine, Unslice makes the STL (and the threads list and extra bodies); the STEP settings below are not used.';s.insertBefore(h,s.children[1])}}}
