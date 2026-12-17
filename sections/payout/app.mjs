
import {detect,review} from './engine.mjs';
const $=id=>document.getElementById(id);
const el=(tag,s)=>{const n=document.createElement(tag);n.textContent=s;return n;};
let approved,receipts,demo=false;
const profiles={1:'The first October payment matches the approval.',2:'September matched. October was paid twice.',3:'Refund leaves 0.06 ARB still outstanding.',4:'The recorded adjustment closes the remaining 0.06 ARB.'};
function showChain(){
 const d=detect($('link').value), w=$('chain');w.replaceChildren();
 if(!$('link').value.trim()){w.textContent='Home chain: Gno.land. Payment replay: Arbitrum One.';return;}
 if(!d){w.textContent='Unsupported or unrecognized link. No chain or result was assumed.';return;}
 if(d.chain==='Gno.land'){w.append('Gno.land proposal detected. ',Object.assign(el('a','Open the existing Inspector'),{href:'/gno/'}),'. Paste the proposal there.');}
 else if(d.chain==='Arbitrum One') w.textContent='Arbitrum One transaction detected. This draft reviews loaded records; the URL alone does not load receipts.';
 else w.textContent='Ethereum transaction detected. Ethereum payout comparison is not supported in this draft.';
}
$('detect').onclick=showChain;
$('link').addEventListener('input',showChain);
function render(){
 $('results').replaceChildren();$('notice').textContent='';
 if(!approved||!receipts)return;
 const stage=Number($('stage').value);
 try{
  const out=review(approved,receipts,stage);
  const rows=out.rows.filter(r=>!$('exceptions').checked||!['Matched','Reconciled'].includes(r.status));
  $('notice').textContent=out.unidentified.length?'At least one receipt lacks a trusted obligation link. No payment conclusions are shown.':demo?profiles[stage]:'Comparison of user-supplied records. No independent on-chain verification.';
  for(const r of rows){
   const a=el('article','');a.className='result';
   a.dataset.status=r.status;
   a.append(el('h3',r.id),el('strong',r.status));
   if(r.paid===null)a.append(el('p','Payout identity or receipt history could not be verified.'));
   else {
    const ledger=el('dl','');ledger.className='ledger-data';
    for(const [label,amount] of [['Approved',r.approved],['Paid',r.paid],['Refunded',r.refunded]]) {
     ledger.append(el('div',''));ledger.lastElementChild.append(el('dt',label),el('dd',amount.replace(/\B(?=(\d{3})+(?!\d)(?:\.|$))/g,',')+' ARB'));
    }
    a.append(ledger);
   }
   if(r.remaining!==null&&r.remaining!=='0')a.append(el('p',r.remaining.startsWith('-')?'Excess paid: '+r.remaining.slice(1)+' ARB':'Remaining to pay: '+r.remaining+' ARB'));
   if($('evidence').checked)for(const e of r.evidence){const link=el('a','Receipt '+e.tx.slice(0,10)+'… / log '+e.log);link.href='https://arbiscan.io/tx/'+e.tx;link.target='_blank';link.rel='noreferrer';a.append(link);}
   $('results').append(a);
  }
  if(!rows.length)$('results').append(el('p','No rows match the selected filter.'));
 }catch(e){$('notice').textContent=e.message;}
}
let generation=0;
async function load(fn){const g=++generation;approved=receipts=null;render();$('mode').textContent='Loading…';try{
 const [a,r,label,isDemo]=await fn();if(g!==generation)return;approved=a;receipts=r;demo=isDemo;$('mode').textContent=label;render();
 }catch(e){if(g===generation)$('mode').textContent=e.message;}}
async function parse(file){if(!file||file.size>1_000_000)throw Error('Select both JSON files, up to 1 MB each.');return JSON.parse(await file.text());}
$('sample').onclick=()=>load(async()=>{const files=await Promise.all(['/payout/approvals.json','/payout/receipts.json'].map(async p=>{const r=await fetch(p);if(!r.ok)throw Error('Sample unavailable.');return r.json();}));return [...files,'Recorded Arbitrum case. Payment-to-period assignments come from the published program reconciliation, not from addresses or transfer amounts alone.',true];});
$('import').onclick=()=>load(async()=>[await parse($('approvals').files[0]),await parse($('receipts').files[0]),'Uploaded locally. No files leave this browser.',false]);
for(const id of ['stage','exceptions','evidence'])$(id).onchange=render;

