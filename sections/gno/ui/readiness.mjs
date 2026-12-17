
const $=id=>document.getElementById(id);
const el=(t,s='')=>Object.assign(document.createElement(t),{textContent:s});
let generation=0,current=null;
const known='g1m0rgan0rla00ygmdmp55f5m0unvsvknluyg2a4';
const missing='g1rppw28c4u4h2pmf46q3956uv44zjwapelctsac';
const say=s=>{$('ready-status').textContent=s;};
function headline(d){
 const p=d.compare;
 if(!p)return d.covered_now?'Submission gate would let this address through':'This address would be blocked at the submission gate';
 if(p.opens_gate_to_everyone||p.restricts_open_gate)return 'The proposal would change how the gate works';
 if(p.would_lose_access.length)return 'The proposal would block other addresses that currently pass';
 return p.candidate_would_pass?'The proposal would cover this address':'The proposal would still miss this address';
}
function next(d){
 const p=d.compare;
 if(!p)return d.covered_now?'No change to this gate is needed for this address.':'If the DAO intends to give this address access, the smallest list edit is to add it and keep every existing entry.';
 if(p.opens_gate_to_everyone)return 'Review this separately. An empty list opens this gate to everyone; it is not a one-address fix.';
 if(p.restricts_open_gate)return 'Review this separately. It replaces an open gate with a restricted one.';
 if(p.would_lose_access.length)return 'Review the addresses that would lose access before using this as an admission fix.';
 if(!p.candidate_would_pass)return 'If the DAO intends to cover this address, add it to the proposed list without removing existing entries, then recheck the revised plan.';
 if(p.other_list_additions.length)return 'This covers the candidate and adds other addresses. Review those additions separately.';
 return 'This addresses the submission gate for the candidate. Recheck observed membership and access after any approved changes take effect.';
}
const isFresh=d=>d?.status==='verified' && Number.isSafeInteger(d.snapshot_height) && Number.isFinite(Date.parse(d.checked_at)) && Date.now()-Date.parse(d.checked_at)<90000 && Date.parse(d.checked_at)-Date.now()<5000;
function display(d,old){
 current=d;
 const p=d.compare;
 $('ready-verdict').textContent=headline(d);
 $('ready-plain').textContent=d.already_t1?'This person is already a Tier 1 member. Membership and submission access are separate.':'This address is not on the observed Tier 1 roster. The gate check does not say whether the person is eligible to join.';
 const facts=[
  ['Tier 1 membership now',d.already_t1?'Observed':'Not observed'],
  ['Submission gate now',d.covered_now?'Would pass this gate':'Blocked by this gate'],
 ];
 if(p)facts.push(['If proposal #'+p.proposal_id+' executes',p.candidate_would_pass?'Would pass this gate':'Still blocked'],['Other listed additions',String(p.other_list_additions.length)],['Known addresses that would lose access',String(p.would_lose_access.length)]);
 if(old)facts.push(['Compared with block '+old.snapshot_height,(old.covered_now?'Passed':'Blocked')+' then; '+(d.covered_now?'passes':'blocked')+' now.'],['Recheck',d.already_t1&&d.covered_now?'Membership and submission-gate access both observed now. This does not establish which transaction caused them.':'Membership and submission-gate access are not both observed yet.']);
 $('ready-facts').replaceChildren();
 for(const [k,v] of facts)$('ready-facts').append(el('dt',k),el('dd',v));
 $('ready-next').textContent=next(d);
 const ev=$('ready-evidence');ev.replaceChildren();
 ev.append(el('p','Candidate: '+d.subject),el('p','Observed blocks '+d.state_window.join(' to ')+'. Checked '+d.checked_at+'.'));
 const list=p?[
  ['Other proposed additions',p.other_list_additions],
  ['Proposed listed removals',p.listed_removals],
  ['Known addresses that would lose access',p.would_lose_access],
 ]:[['Minimum list addition for this address',d.minimum_from_current]];
 for(const [label,values] of list)ev.append(el('p',label+': '+(values.length?values.join(', '):'None.')));
 for(const s of d.sources){
  const u=new URL(s.url);
  if(u.protocol==='https:'&&['gno.land','rpc.gno.land'].includes(u.hostname)){
   const l=el('a',s.label||'Open source');l.href=u.href;l.target='_blank';l.rel='noopener noreferrer';ev.append(l);
  }
 }
 $('ready-result').hidden=false;
 say(old?'Fresh check complete. An observed result is not evidence of how the change occurred.':'Checked against current GovDAO evidence. Nothing was submitted.');
}
async function run(recheck=false){
 const old=recheck?current:null;
 const candidate=(old?.subject||$('ready-candidate').value).trim();
 const proposal=recheck?'':$('ready-proposal').value.trim();
 const token=++generation;current=null;$('ready-result').hidden=true;$('ready-submit').disabled=true;
 try{
  if(!/^g1[0-9a-z]{38}$/.test(candidate))throw Error('Enter a full lowercase public Gno address.');
  let id=null;
  if(proposal){const m=/^https:\/\/gno\.land\/r\/gov\/dao:([1-9][0-9]{0,8})\/?$/.exec(proposal);if(!m)throw Error('Paste an official GovDAO proposal URL, such as the #21 example.');id=m[1];}
  say(recheck?'Rechecking current roster and gate…':'Checking the current roster and submission gate…');
  const q=new URLSearchParams({candidate});if(id)q.set('proposal',id);
  const r=await fetch('/api/gno/readiness?'+q,{cache:'no-store'});const d=await r.json();
  if(token!==generation)return;
  if(!r.ok||!isFresh(d)||d.subject!==candidate||String(d.compare?.proposal_id??'')!==String(id??''))throw Error(d.reason||d.error||'Could not verify this plan from fresh evidence.');
  display(d,old);
 }catch(e){if(token===generation)say(e.message);}
 finally{if(token===generation)$('ready-submit').disabled=false;}
}
$('ready-form').onsubmit=e=>{e.preventDefault();run();};
$('ready-recheck').onclick=()=>run(true);
$('ready-copy').onclick=async()=>{
 if(!isFresh(current)){say('Evidence is older than 90 seconds. Recheck before copying a note.');return;}
 const d=current;
 const text=[
  'GovDAO admission review: '+d.subject,'Chain: '+d.chain,'Observed blocks: '+d.state_window.join('–'),headline(d),next(d),
  'Tier 1 membership now: '+(d.already_t1?'observed':'not observed'),
  'Current MsgRun submission gate: '+(d.covered_now?'passes':'blocked'),
  d.compare?'Pending proposal #'+d.compare.proposal_id+' would '+(d.compare.candidate_would_pass?'cover':'miss')+' this address.':'No pending replacement reviewed.',
  ...(d.compare ? [
   'Other proposed additions: '+(d.compare.other_list_additions.join(', ')||'none.'),
   'Proposed listed removals: '+(d.compare.listed_removals.join(', ')||'none.'),
   'Known addresses that would lose access: '+(d.compare.would_lose_access.join(', ')||'none.'),
  ] : []),
  'Submission gate only. Not a vote or execution instruction.',
  ...d.sources.map(s=>s.url)
 ].join('\n');
 try{await navigator.clipboard.writeText(text);say('Copied review note. Nothing was sent.');}catch{say('Could not copy. Open “Review the addresses and evidence” to copy the details manually.');}
};
function fill(c){$('ready-candidate').value=c;$('ready-proposal').value='https://gno.land/r/gov/dao:21';run();}
$('ready-example').onclick=()=>fill(known);
$('ready-missed').onclick=()=>fill(missing);
for(const id of ['ready-candidate','ready-proposal'])$(id).oninput=()=>{generation++;current=null;$('ready-result').hidden=true;$('ready-submit').disabled=false;say('Inputs changed. Check the plan to see a fresh result.');};


{ const linkedPlan = new URLSearchParams(location.search).get('plan'); if(linkedPlan && /^[1-9][0-9]{0,8}$/.test(linkedPlan)) $('ready-proposal').value='https://gno.land/r/gov/dao:'+linkedPlan; }
