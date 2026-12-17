
import {preflight,parseDraft,validateReceipts,encode} from './preflight-engine.mjs';
import {units} from './engine.mjs';
const $=id=>document.getElementById(id), el=(tag,text='')=>Object.assign(document.createElement(tag),{textContent:text});
const ARB='0x912ce59144191c1204e64559fe8253a0e49e6548';
const SAFE_MULTI=new Set(['0xa238cbeb142c10ef7ad8442c6d1f9e89e07e7761','0x998739bfdaadde7c933b942a68053933098f9eda','0x38869bf66a61cf6bdb996a6ae40d5853fd43b526','0x9641d764fc13c8b624c04430c7356c1c7c8102e2','0x40a2accbd92bca938b02010e17a5b8929b49130d','0xa1dabef33b3b82c7814b6d82a79e50f4ac44102b']);
const fmt=x=>String(x).replace(/\B(?=(\d{3})+(?!\d)(?:\.|$))/g,',')+' ARB';
let state=null,gen=0,queued=null,queueGen=0;
function text(id,value){$(id).textContent=value;}
function reset(){++gen;state=null;$('assignments').replaceChildren();$('results').replaceChildren();$('check').hidden=true;$('check').disabled=false;}
function status(s){text('review-note',s);}
async function get(url){
 const r=await fetch(url,{cache:'no-store'}); const d=await r.json();
 if(!r.ok)throw Error(d.error||'A public source did not respond.');return d;
}
async function readFile(f){if(!f||f.size>750000)throw Error('Choose a JSON file below 750 KB for each of the three inputs.');return JSON.parse(await f.text());}
async function verified(history){
 if(!history||!Array.isArray(history.entries)||history.entries.length>120)throw Error('Use a receipt file with at most 120 assigned records.');
 const keys=[...new Set(history.entries.map(r=>String(r?.tx).toLowerCase()))];
 if(keys.length>20||keys.some(x=>!/^0x[0-9a-f]{64}$/.test(x)))throw Error('Use at most 20 distinct public Arbitrum transaction hashes.');
 const result=new Map();
 for(let i=0;i<keys.length;i+=4){
  const set=keys.slice(i,i+4);const found=await Promise.all(set.map(x=>get('/api/payout/receipt?'+new URLSearchParams({tx:x}))));
  for(let j=0;j<set.length;j++)result.set(set[j],found[j]);
 }
 return validateReceipts(history,result);
}
function render(output,mode){
 $('results').replaceChildren();
 const flagged=output.rows.filter(r=>r.status!=='Matches supplied approval').length;
 status(flagged?(flagged===1?'1 payment needs attention.':flagged+' payments need attention.'):'Every row matches the approvals and history supplied. That is not a safety guarantee.');
 const note=el('p',mode); note.className='preflight-source';$('results').append(note);
 for(const r of output.rows){
  const a=el('article');a.className='result';a.dataset.status=r.status.startsWith('Would')||r.status==='Doesn’t match approval'?'Overpaid':r.status;
  a.append(el('h3',r.id),el('strong',r.status),el('p',r.why));
  const d=el('dl');d.className='ledger-data';
  for(const [key,value] of [['Prepared',r.amount],['Approved',r.approved],['Previously paid, net',r.priorNet]])if(value!=null){const item=el('div');item.append(el('dt',key),el('dd',fmt(value)));d.append(item);}
  if(d.childElementCount)a.append(d);
  if(r.recipient){const detail=el('details');const s=el('summary','Payout wallet and receipts');detail.append(s,el('p',r.recipient));
   for(const e of r.evidence){const link=el('a','Prior receipt '+e.tx.slice(0,10)+'… / log '+e.log);link.href='https://arbiscan.io/tx/'+e.tx;link.target='_blank';link.rel='noreferrer';detail.append(link);}
   a.append(detail);
  }
  $('results').append(a);
 }
}
function draftObject(safe,rows){return {version:'1.0',chainId:'42161',meta:{createdFromSafeAddress:safe},transactions:rows};}
$('demo').onclick=async()=>{
 reset();const t=gen;$('demo').disabled=true;status('Checking the example’s prior receipt on Arbitrum…');
 try{
  const [a,h]=await Promise.all([get('/payout/approvals.json'),get('/payout/receipts.json')]);
  const candidate=h.entries.filter(r=>r.stage===2);
  const draft=draftObject(a.treasury,candidate.map(r=>({to:r.token,value:'0',data:encode(r.to,units(r.amount).toString())})));
  const before={...h,entries:h.entries.filter(r=>r.stage<2)};
  const ok=await verified(before);
  if(t!==gen)return;
  text('mode','Historical replay: the prepared batch was reconstructed from the real later transfers, not read from a pending Safe.');
  render(preflight(a,before,draft,candidate.map(r=>r.id),{complete:true,verified:ok,stage:1}),'Recorded approvals and payment-period assignments. The prior transaction receipt was rechecked on Arbitrum.');
 }catch(e){if(t===gen)status('Can’t verify the example. '+e.message);}
 finally{$('demo').disabled=false;}
};
function bind(a,h,d,origin){
 const p=parseDraft(d); state={a,h,d,origin,p};
 $('assignments').replaceChildren();
 if(!Array.isArray(a.approvals)||a.approvals.length>1000)throw Error('Invalid approval list.');
 for(const row of p.rows){
  const arow=el('div');arow.className='assignment';
  if(row.reason){arow.append(el('strong','Transfer '+(row.i+1)),el('p',row.reason));}
  else {
   const label=el('label','Transfer '+(row.i+1)+': '+fmt(row.value));label.htmlFor='bind-'+row.i;
   const select=el('select');select.id=label.htmlFor;
   const none=el('option','Choose the approved payment');none.value='';select.append(none);
   for(const r of a.approvals){if(typeof r?.id!=='string')throw Error('Invalid approval ID.');const o=el('option',r.id);o.value=r.id;select.append(o);}
   select.onchange=()=>{$('results').replaceChildren();status('Ready to check the selected approvals.');};
   arow.append(label,el('p',row.recipient),select);
  }
  $('assignments').append(arow);
 }
 $('check').hidden=false;status('Link each transfer to the approval it is intended to settle.');text('mode',origin);
}
$('prepare').onclick=async()=>{
 reset();const t=gen;status('Reading selected files…');
 try{
  const [a,h]=await Promise.all([readFile($('approved').files[0]),readFile($('ledger').files[0])]);
  const d=$('draft').files[0]?await readFile($('draft').files[0]):queued?.draft;
  if(!d)throw Error('Choose a Safe export or select a transaction from the public queue first.');
  if(t!==gen)return;bind(a,h,d,$('draft').files[0]?'Prepared Safe export. This is not proof that Safe queued it.':'Selected from the public Safe queue. Its signing or execution status can still change.');
 }catch(e){if(t===gen){reset();status(e.message);}}
};
$('check').onclick=async()=>{
 if(!state)return;const t=++gen,s=state,complete=$('complete').checked;
 const mapping=s.p.rows.map(r=>$('bind-'+r.i)?.value||'');
 $('check').disabled=true;$('results').replaceChildren();status('Checking the supplied receipt references on Arbitrum…');
 try{
  const ok=await verified(s.h);
  if(t!==gen)return;
  render(preflight(s.a,s.h,s.d,mapping,{complete,verified:ok}),complete?'Receipt amounts and wallets were checked on Arbitrum. Approval, payment-period assignments and coverage are supplied by you.':'Receipts were checked, but complete history was not confirmed. A match is withheld.');
 }catch(e){
  if(t!==gen)return;
  try{render(preflight(s.a,s.h,s.d,mapping,{complete:false,verified:false}),'History could not be verified. '+e.message);}
  catch(err){status(err.message);}
 }finally{if(t===gen)$('check').disabled=false;}
};
for(const id of ['approved','ledger','draft'])$(id).onchange=()=>{if(id==='draft'&&$('draft').files.length)queued=null;reset();status('Records changed. Link transfers again before reviewing.');};
$('complete').onchange=()=>{++gen;$('check').disabled=false;$('results').replaceChildren();if(state)status('History confirmation changed. Check the payments again.');};
function queueDraft(item,safe){
 if(!item||typeof item.to!=='string'||typeof item.data!=='string'||typeof item.value!=='string')throw Error('Safe did not expose enough transaction details.');
 if(item.operation===0)return draftObject(safe,[{to:item.to,value:item.value,data:item.data,operation:0}]);
 if(item.operation!==1||!SAFE_MULTI.has(item.to.toLowerCase())||item.value!=='0')throw Error('This queued action is not a supported direct transfer or Safe MultiSend.');
 const raw=item.data.toLowerCase();
 if(!/^0x8d80ff0a[0-9a-f]+$/.test(raw)||raw.length>30000||raw.length<138||raw.length%2)throw Error('Unrecognized Safe MultiSend data.');
 const word=x=>BigInt('0x'+raw.slice(x,x+64));
 if(word(10)!==32n)throw Error('Nonstandard Safe MultiSend layout.');
 const n=Number(word(74));const end=138+2*n,pad=138+64*Math.ceil(n/32);
 if(n<85||pad!==raw.length||!/^[0]*$/.test(raw.slice(end)))throw Error('Malformed or incomplete Safe MultiSend batch.');
 const rows=[];
 for(let i=138;i<end;){
  if(i+170>end||rows.length>=80)throw Error('Malformed or oversized Safe MultiSend batch.');
  const op=parseInt(raw.slice(i,i+2),16), to='0x'+raw.slice(i+2,i+42), value=word(i+42).toString(), bytes=Number(word(i+106));
  if(bytes>12000||i+170+2*bytes>end)throw Error('Incomplete transaction in Safe MultiSend.');
  rows.push({to,value,data:'0x'+raw.slice(i+170,i+170+2*bytes),operation:op});i+=170+2*bytes;
 }
 return draftObject(safe,rows);
}
$('queue').onclick=async()=>{
 const t=++queueGen;$('queue-list').replaceChildren();text('queue-note','Reading Safe’s public Arbitrum queue…');
 try{
  const d=await get('/api/payout/queue?'+new URLSearchParams({safe:$('safe-address').value.trim()}));
  if(t!==queueGen)return;
  text('queue-note',d.count?d.count+' pending '+(d.count===1?'transaction':'transactions')+' reported by Safe.':'Safe reported no pending transactions for this address at this check.');
  for(const item of d.items){
   const b=el('button','Use queued transaction '+item.safeTxHash.slice(0,12)+'…');b.type='button';
   b.onclick=()=>{try{const draft=queueDraft(item,d.safe);queued={draft};$('draft').value='';reset();$('own-files').open=true;text('mode','Queued Safe transaction selected. Add the approval list and assigned receipts.');status('Add the two record files to review the selected Safe transaction.');}catch(e){text('queue-note',e.message);}};
   $('queue-list').append(b);
  }
 }catch(e){if(t===queueGen)text('queue-note','Queue not verified. '+e.message);}
};
$('safe-address').oninput=()=>{++queueGen;$('queue-list').replaceChildren();text('queue-note','');};

