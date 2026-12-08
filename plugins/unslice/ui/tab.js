var US_MODE='print',US_GUESS=null;
// 0.3.2: one plug-in, one kind, every mode. An STL-only result has no STEP for the 3D viewer, so the page is told not
// to preview Unslice jobs while an STL-only one is started, and to again for the others.
function usPreview(on){try{const i=NO_PREVIEW.indexOf('unslice');if(on&&i>=0)NO_PREVIEW.splice(i,1);if(!on&&i<0)NO_PREVIEW.push('unslice')}catch(e){}}
hookDrop('unslice','.gcode,.gco,.g,.gc,.3mf,.ufp,.bgcode,.nc,.ngc,.tap,.cnc,.txt');
// the STL-only button follows the main button (enabled once a file is chosen, disabled while a job runs)
(function(){const a=$('b-unslice'),b=$('b-unslice-stl');if(!a||!b)return;const sync=()=>{b.disabled=a.disabled;
  b.classList.toggle('hide',a.classList.contains('hide')||US_MODE!=='print')};sync();new MutationObserver(sync).observe(a,{attributes:true})})();
// ---- machine mode (0.3.0): 3D printer, CNC router or laser (since 0.3.2 all one plug-in, told apart by the machine
// setting); the switch says plainly what changes, and a dropped file is sniffed so a mismatch is caught early.
const US_NAME={print:'3D printer',cnc:'CNC router',laser:'laser'};
const US_WARN={print:'',
  cnc:'<b>CNC router mode.</b> The file is read as a router\'s toolpath: the cutter you set below is swept along it and taken out of a block of stock. A 3D-printer file will look wild in this mode.',
  laser:'<b>Laser mode.</b> The file is read as a laser\'s burn path: cuts become the part\'s outline (less half the beam width), engraving becomes areas. A 3D-printer or CNC file will look wild in this mode.'};
const US_WHAT={print:$('us-what')?$('us-what').innerHTML:'',
  cnc:'Unslice rebuilds the machined part: the swept cutter is taken out of the stock, giving a STEP and an STL. <b>Experimental</b>: tested on generated G-code only so far.',
  laser:'Unslice rebuilds the laser-cut part: a DXF and SVG drawing, and a STEP of the sheet part at the thickness you give. <b>Experimental</b>: tested on generated G-code only so far.'};
function usMode(m){US_MODE=m;
  document.querySelectorAll('#us-mode button').forEach(b=>b.classList.toggle('on',b.dataset.m===m));
  const w=$('us-mode-warn');w.innerHTML=US_WARN[m];w.classList.toggle('hide',!US_WARN[m]);
  $('us-what').innerHTML=US_WHAT[m];
  $('us-opt-print').classList.toggle('hide',m!=='print');$('us-opt-cnc').classList.toggle('hide',m!=='cnc');
  $('us-opt-laser').classList.toggle('hide',m!=='laser');$('us-out-print').classList.toggle('hide',m!=='print');
  $('us-bodies').classList.toggle('hide',m!=='print');
  const b=$('b-unslice');b.textContent=m==='print'?'Unslice':(m==='cnc'?'Unslice (CNC)':'Unslice (laser)');
  const s=$('b-unslice-stl');if(s)s.classList.toggle('hide',m!=='print'||b.classList.contains('hide'));
  usShowGuess()}
// a cheap look at the first 1.5 MB: the same rules as machine.guess() on the computer's side
function usGuess(t){let e=0,neg=0,tool=0,m3=0,m4=0,m106=0,smax=0,zc=0,xy=0,z=null,ph=0,lh=0,ch=0;
  const lines=t.split(/\r?\n/);const n=Math.min(lines.length,200000);
  for(let i=0;i<n;i++){let L=lines[i];const c=(L.split(';')[1]||'')+((L.match(/\(([^)]*)\)/)||[])[1]||'');
    if(c&&i<3000){if(/flavor|;layer|layer_change|feature|type:|cura|prusaslicer|orcaslicer|bambu|filament|nozzle/i.test(';'+c))ph++;
      if(/lightburn|lasergrbl|laserweb|laser|engrav/i.test(c))lh++;if(/spindle|end ?mill|fusion|vectric|carbide|estlcam|router|mill|t\d+\s*d\s*=/i.test(c))ch++}
    L=L.split(';')[0].replace(/\([^)]*\)/g,' ').toUpperCase();if(!L.trim())continue;
    const w={};(L.match(/[A-Z]\s*[-+]?(?:\d+\.?\d*|\.\d+)/g)||[]).forEach(x=>{w[x[0]]=parseFloat(x.slice(1))});
    if('M'in w){if(w.M===3)m3++;else if(w.M===4)m4++;else if(w.M===6)tool++;else if(w.M===106||w.M===107)m106++}
    if('S'in w)smax=Math.max(smax,w.S);if('T'in w&&!('M'in w)&&!('G'in w))tool++;
    if('G'in w&&[0,1,2,3].includes(w.G)){if('Z'in w){if(z!==null&&Math.abs(w.Z-z)>1e-6)zc++;z=w.Z}
      if('X'in w||'Y'in w){xy++;if(z!==null&&z<-0.05&&w.G!==0)neg++;if('E'in w&&w.G===1)e++}}}
  if(e>50||(ph>=3&&e>0))return{kind:'print',why:e+' extrusion moves'};
  let c=0,l=0,why=[];if(neg>10){c+=3;why.push(neg+' cutting moves below Z0')}if(tool){c+=2;why.push('tool changes')}
  if(smax>=3000){c+=2;why.push('spindle S'+smax)}c+=Math.min(ch,3);
  if((m3||m4||m106)&&smax>0&&smax<=1000){l+=2;why.push('power S0-'+smax)}if(m4)l++;
  if(zc<=4&&xy>20&&(m3||m4||m106)){l+=2;why.push('burning at one height')}l+=Math.min(lh,3);
  if(Math.max(c,l)<2)return{kind:'unknown',why:''};return{kind:c>l?'cnc':'laser',why:why.join(', ')}}
function usShowGuess(){const g=$('us-guess');if(!US_GUESS||US_GUESS.kind==='unknown'||US_GUESS.kind===US_MODE){g.classList.add('hide');return}
  g.innerHTML='This file looks like <b>'+US_NAME[US_GUESS.kind]+'</b> G-code ('+esc(US_GUESS.why)+'), but the mode is '+US_NAME[US_MODE]+
    '. <button type="button" class="btn2" onclick="usMode(\''+US_GUESS.kind+'\')">Switch to '+US_NAME[US_GUESS.kind]+'</button>';
  g.classList.remove('hide')}
function usSniff(f){US_GUESS=null;usShowGuess();if(!f)return;
  if(/\.(3mf|ufp|bgcode)$/i.test(f.name)){US_GUESS={kind:'print',why:'a slicer package'};usShowGuess();return}
  f.slice(0,1500000).text().then(t=>{US_GUESS=usGuess(t);usShowGuess()}).catch(()=>{})}
(function(){const d=$('d-unslice'),p=$('pick');let mine=false;
  d.addEventListener('drop',e=>{if(e.dataTransfer&&e.dataTransfer.files[0])usSniff(e.dataTransfer.files[0])});
  d.addEventListener('click',()=>{mine=true});
  p.addEventListener('change',()=>{if(mine&&p.files[0])usSniff(p.files[0]);mine=false})})();
// ---- bodies (0.3.1): the toolbox's 0.12.4 recipe for a sliced plate. The list is made by a quick job of its own
// (task list_bodies: reads the moves, no rebuild); unticked bodies go to the rebuild as skip_bodies, with the count
// that was listed so the computer can refuse a list made for another file or other settings.
var UB={list:null,file:null,count:0,sig:'',busy:false};
function usBSig(){return [$('us-support').checked,$('us-brim').checked,$('us-object').value,$('us-plate').value].join('|')}
function usBClear(){UB.list=null;UB.file=null;$('ub-g').innerHTML='';$('ub-bar').classList.add('hide');$('ub-s').textContent='';
  $('ub-list').disabled=!sel['unslice']}
UPLOADED['unslice']=(function(prev){return function(){usBClear();if(prev)prev()}})(UPLOADED['unslice']);
async function usBodies(){if(UB.busy||!sel['unslice'])return;const st=$('ub-s'),btn=$('ub-list'),fid=sel['unslice'],sig=usBSig();
  UB.busy=true;btn.disabled=true;usBClear();btn.disabled=true;st.textContent='Reading the moves…';
  try{const jid=(await api('/api/run',{kind:'unslice',file:fid,params:{task:'list_bodies',include_support:$('us-support').checked,
      include_brim:$('us-brim').checked,object:$('us-object').value,plate:$('us-plate').value}})).job;
    for(;;){await new Promise(r=>setTimeout(r,700));const j=await api('/api/job/'+jid+'?since=99999');
      if(j.state==='error'||j.state==='cancelled'){st.textContent=(j.error||'Listing stopped').replace(/^Error:\s*/,'');break}
      if(j.state==='queued'||j.state==='scheduled')st.textContent='Waiting for a free slot…';
      if(j.state==='done'){const r=await fetch('/api/download/'+jid+'?t='+TOKEN);const d=await r.json();
        if(sel['unslice']!==fid){st.textContent='';break}
        UB.list=d.bodies.map(b=>Object.assign(b,{keep:true}));UB.file=fid;UB.count=d.count;UB.sig=sig;UB.how=d.how;usBDraw();break}}}
  catch(e){st.textContent=e.message}UB.busy=false;btn.disabled=!sel['unslice']}
function usBDraw(){const L=UB.list,g=$('ub-g');g.innerHTML='';$('ub-bar').classList.toggle('hide',L.length<2);
  $('ub-s').textContent=L.length===1?'This plate is one single body, so there is nothing to leave out.':
    L.length+' separate bodies ('+(UB.how==='objects'?'the objects the slicer named':'separate footprints on the bed')+'). Untick the ones to leave out.';
  L.forEach(b=>{const d=document.createElement('label');d.style.cssText='display:block;border:1px solid var(--line);border-radius:8px;padding:6px;cursor:pointer;text-align:center';
   const cv=document.createElement('canvas');cv.width=150;cv.height=100;cv.style.cssText='width:100%;height:auto;background:var(--bg);border-radius:5px';
   const sz=b.size.map(x=>+x.toFixed(x<10?2:1)).join(' × ');
   d.innerHTML='<div><input type="checkbox" '+(b.keep?'checked':'')+'> <b>Body '+b.n+'</b>'+(b.name?' <span class="hint">'+esc(b.name)+'</span>':'')+'</div>';d.insertBefore(cv,d.firstChild);
   d.insertAdjacentHTML('beforeend','<div class="hint">'+sz+' mm<br>about '+(b.plastic>=1000?(b.plastic/1000).toFixed(2)+' cm³':b.plastic.toFixed(0)+' mm³')+' of plastic · '+b.layers+' layers</div>');
   const cb=d.querySelector('input');cb.onchange=()=>{b.keep=cb.checked;d.style.opacity=b.keep?1:0.4;usBCount()};d.style.opacity=b.keep?1:0.4;
   if(b.tris&&typeof bpThumb==='function')try{bpThumb(cv,b.tris)}catch(e){}g.appendChild(d)});usBCount()}
function usBSet(m){if(!UB.list)return;UB.list.forEach(b=>b.keep=m==='all'?true:m==='none'?false:!b.keep);usBDraw()}
function usBCount(){const L=UB.list||[],k=L.filter(b=>b.keep).length;$('ub-c').textContent=k+' of '+L.length+' kept'+(k===0?' — keep at least one':'')}
// what the rebuild gets: {} (nothing left out), a refusal sentence, or the numbers to leave out
function usBParams(){if(!UB.list)return{};const out=UB.list.filter(b=>!b.keep).map(b=>b.n);if(!out.length)return{};
  if(UB.file!==sel['unslice'])return{bad:'The list of bodies belongs to another file. List the bodies again, or tick them all.'};
  if(UB.sig!==usBSig())return{bad:'Support, brim, the object name or the plate changed since the bodies were listed. List them again.'};
  if(out.length===UB.list.length)return{bad:'Every body is unticked, so there is nothing to rebuild. Keep at least one.'};
  return{skip_bodies:out.join(','),skip_bodies_of:UB.count}}
function runUnslice(stlOnly){
  if(US_MODE==='laser'){usPreview(true);start('unslice','unslice',{machine:'laser',kerf:$('ul-kerf').value,thickness:$('ul-thick').value,
    engrave_depth:$('ul-depth').value,cuts:$('ul-cuts').value});return}
  if(US_MODE==='cnc'){usPreview(true);start('unslice','unslice',{machine:'cnc',tool_d:$('uc-d').value,tool:$('uc-tool').value,v_angle:$('uc-ang').value,
    stock_top:$('uc-top').value,stock_thickness:$('uc-th').value,stock_margin:$('uc-margin').value,keep:$('uc-keep').value});return}
  const bx=usBParams();if(bx.bad){$('log-unslice').textContent=bx.bad;return}
  usPreview(!stlOnly);
  start('unslice','unslice',{...bx,machine:'print',stl_only:!!stlOnly,step:$('us-step').value, method:$('us-method').value,
  include_support:$('us-support').checked, include_brim:$('us-brim').checked, recenter:$('us-center').checked, undo_compensation:$('us-comp').checked, engraving:$('us-engr').value, threads:$('us-thr').value, export_support:$('us-sup').checked,
  object:$('us-object').value, plate:$('us-plate').value, resolution:$('us-res').value, faces:$('us-faces').value,
  engine:$('us-engine').value})}
