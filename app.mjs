
const $=id=>document.getElementById(id), el=(tag,s)=>{const n=document.createElement(tag);n.textContent=s;return n;};
const result=$('result'), field=$('url'),button=$('inspect-button');let serial=0,timer,controller;
function feedback(state,copy){$('status').dataset.state=state;$('status').textContent=copy;button.disabled=state==='loading';button.textContent=state==='loading'?'Checking…':'Inspect link ↗';field.setAttribute('aria-invalid',String(state==='error'));}
function clear(){result.hidden=true;result.replaceChildren();}
function ext(label,url){
 const u=new URL(url);if(u.protocol!=='https:')return null;
 const n=el('a',label);n.href=u.href;n.target='_blank';n.rel='noopener noreferrer';return n;
}
function value(v){return v==null?'Not available':typeof v==='object'?JSON.stringify(v):String(v);}
function draw(d){
 const title=d.kind==='gno'?d.title.replaceAll(String.fromCharCode(92)+'_','_'):d.title;
 result.append(el('h2',title)); const meta=el('p',d.evidence+' on '+d.chain);meta.className='result-meta'; const state=el('p','Status: '+d.state);state.className='result-state';result.append(meta,state);
 const scope=el('p',d.scope+' Effects not verified.');scope.className='scope';result.append(scope);
 const facts=document.createElement('dl');facts.className='facts';
 for(const [k,v] of Object.entries(d.details??{})){facts.append(el('dt',k),el('dd',value(v)));}
 result.append(facts);
 if(d.rows?.length){
  const detail=el('details','');detail.open=true;detail.append(el('summary','Recorded choices or actions'));
  const rows=el('ul','');rows.className='rows';
  for(const r of d.rows){const li=el('li','');for(const [k,v] of Object.entries(r))if(v!=null)li.append(el('div',k.replaceAll('_',' ')+': '+value(v)));rows.append(li);}
  detail.append(rows);result.append(detail);
 }
 if(d.description){const desc=el('details','');desc.append(el('summary','Original description or reference'),el('pre',d.description));result.append(desc);}
 const links=el('div','');links.className='links';links.append(ext('Open original source',d.url));
 if(d.receipt)links.append(ext('Open creation receipt',d.receipt));
 if(d.kind==='gno'){
  const a=el('a',d.key==='21'?'Compare this submission-gate proposal':'Open Gno.land impact checker');
  a.href=d.key==='21'?'/gno/?access=21#submission-access':'/gno/?proposal='+encodeURIComponent(d.key);
  const plan=el('a','Check this against an admission plan');plan.href='/gno/?plan='+encodeURIComponent(d.key)+'#admission-readiness';links.append(a,plan);
 }
 result.append(links);result.hidden=false;
}
async function go(){
 clearTimeout(timer);controller?.abort();const seq=++serial;clear(); const url=field.value.trim();
 if(!url){feedback('idle','Paste a proposal or creation transaction link.');return;}
 controller=new AbortController();feedback('loading','Checking the linked source…');
 try{
  const rs=await fetch('/api/inspect?'+new URLSearchParams({url}),{cache:'no-store',signal:controller.signal});
  const d=await rs.json();if(seq!==serial)return;
  if(!rs.ok){feedback('error',d.error??'Could not verify that link.');return;}
  draw(d);
  feedback('success','Source record loaded.');
 }catch(e){if(seq===serial)feedback('error','The local verifier or public source did not respond. Try again.');}
}
$('form').onsubmit=e=>{e.preventDefault();go();};
field.addEventListener('input',()=>{clearTimeout(timer);controller?.abort();serial++;clear();feedback('idle',field.value.trim()?'Checking link format…':'Known links open automatically as you paste them.');timer=setTimeout(go,550);});

const examples={rows:[],chain:'BNB Smart Chain'};
const names={'BNB Chain':'BNB Smart Chain','BNB Smart Chain':'BNB Smart Chain','Gno.land':'Gno.land','Ethereum':'Ethereum','Solana':'Solana','Cosmos Hub':'Cosmos Hub','Osmosis':'Osmosis','Injective':'Injective','Arbitrum One':'Arbitrum One','Optimism':'Optimism','Base':'Base','Polygon':'Polygon','Avalanche':'Avalanche'};
function chainName(label){const name=label.split(':',1)[0];return names[name]||name;}
function fillExamples(chain){
 examples.chain=chain;
 for(const b of $('chain-list').querySelectorAll('button'))b.setAttribute('aria-pressed',String(b.dataset.chain===chain));
 const selected=examples.rows.filter(e=>chain==='All networks'||e.chain===chain);
 $('example-heading').textContent=chain;
 $('example-summary').textContent=selected.length+' tested '+(selected.length===1?'example':'examples')+'.';
 $('example-list').replaceChildren();
 for(const e of selected){
  const b=el('button','');b.type='button';b.className='example-open';
  const title=el('span',e.title);const detail=el('small',e.kind);const arrow=el('span','↗');arrow.setAttribute('aria-hidden','true');arrow.className='example-arrow';
  b.append(title,detail,arrow);b.onclick=()=>{field.value=e.url;$('example-browser').open=false;field.focus({preventScroll:true});go();};
  const li=el('li','');li.append(b);$('example-list').append(li);
 }
}
fetch('/examples.json').then(r=>{if(!r.ok)throw Error();return r.json();}).then(rows=>{
 examples.rows=rows.map(([label,url])=>({chain:chainName(label),title:label.slice(label.indexOf(':')+1).trim(),kind:/snapshot/i.test(label)?'Off-chain vote':'On-chain record',url}));
 const chains=['All networks',...new Set(examples.rows.map(e=>e.chain))];
 $('example-count').textContent=examples.rows.length+' examples';
 for(const chain of chains){
  const b=el('button','');b.type='button';b.dataset.chain=chain;
  b.append(el('span',chain),el('small',String(examples.rows.filter(e=>chain==='All networks'||e.chain===chain).length)));
  b.onclick=()=>fillExamples(chain);$('chain-list').append(b);
 }
 fillExamples(examples.chain);
}).catch(()=>{$('example-summary').textContent='Examples are unavailable. You can still paste a link.';});

// Adena asks the visitor for permission; this flow never requests a signature.
const connect=$('wallet-connect'), walletStatus=$('wallet-status'), walletSetup=$('wallet-setup');
connect?.addEventListener('click',async()=>{
 const wallet=globalThis.adena;
 walletSetup.hidden=true;
 if(typeof wallet?.AddEstablish!=='function'||typeof wallet?.GetAccount!=='function'){
  walletStatus.textContent='Adena isn’t available in this browser.';
  walletSetup.hidden=false;
  return;
 }
 connect.disabled=true;
 walletStatus.textContent='Confirm the connection in your Adena extension.';
 try{
  const established=await wallet.AddEstablish('Proposal Inspector');
  if(established?.code!==0){walletStatus.textContent='Wallet connection wasn’t approved.';return;}
  const account=await wallet.GetAccount();
  if(account?.code!==0||!/^g1[a-z0-9]{38}$/.test(account?.data?.address??'')){
   walletStatus.textContent='Adena didn’t return a usable Gno address.';return;
  }
  if(account.data.chainId!=='onyx-1'){
   walletStatus.textContent='Switch Adena to Onyx (onyx-1), then check again.';
   walletSetup.hidden=false;
   return;
  }
  walletStatus.textContent='Adena connected on Onyx: '+account.data.address;
  connect.textContent='Check wallet';
 }catch{walletStatus.textContent='Couldn’t connect to Adena. Unlock the extension and try again.';}
 finally{connect.disabled=false;}
});
