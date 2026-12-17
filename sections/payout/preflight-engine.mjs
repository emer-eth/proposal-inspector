
import {units,amount,review} from './engine.mjs';
const ARB='0x912ce59144191c1204e64559fe8253a0e49e6548';
const address=/^0x[0-9a-fA-F]{40}$/, dataRE=/^0x[0-9a-fA-F]{136}$/;
const zero=v=>v==='0'||v==='0x0';
const dec=/^(?:0|[1-9]\d{0,77})$/;
const hash=/^0x[0-9a-f]{64}$/i;
const isString=(pat,value)=>typeof value==='string'&&pat.test(value);
export function encode(addressValue,n) {
 if(!isString(address,addressValue)||!isString(dec,n)||BigInt(n)>2n**256n-1n)throw Error('Malformed ARB transfer.');
 return '0xa9059cbb'+addressValue.slice(2).toLowerCase().padStart(64,'0')+BigInt(n).toString(16).padStart(64,'0');
}
export function parseDraft(d) {
 if(!d||d.version!=='1.0'||(d.chainId!=='42161'&&d.chainId!==42161)||!Array.isArray(d.transactions)||!d.transactions.length||d.transactions.length>80||
    !isString(address,d.meta?.createdFromSafeAddress))throw Error('Choose an Arbitrum One Safe Transaction Builder export with the Safe address recorded.');
 const rows=d.transactions.map((t,i)=>{
  const refusal=reason=>({i,reason});
  if(!t||!isString(address,t.to)||t.to.toLowerCase()!==ARB||!zero(t.value)||(t.operation!=null&&t.operation!==0))return refusal('Only direct ARB transfers with no attached ETH can be checked.');
  let typed=null;
  if(t.contractMethod!=null){
   const m=t.contractMethod, keys=m?.inputs?.map?.(x=>x.type);
   if(m?.name!=='transfer'||keys?.length!==2||keys[0]!=='address'||keys[1]!=='uint256')return refusal('Unrecognized transfer method.');
   const [first,second]=m.inputs.map(x=>x.name);
   const inputs=t.contractInputsValues;
   if(!first||!second||first===second||!inputs||Object.keys(inputs).length!==2)return refusal('Transfer fields are missing or ambiguous.');
   try{typed=encode(inputs[first],inputs[second]);}catch{return refusal('The recipient or raw token amount is invalid.');}
  }
  const d=typeof t.data==='string'&&t.data!==''?t.data.toLowerCase():null;
  if(t.data!=null&&typeof t.data!=='string')return refusal('Calldata is not a valid string.');
  if(d&&typed&&d!==typed)return refusal('Typed transfer and calldata disagree.');
  const bytes=d||typed;
  if(!isString(dataRE,bytes)||!bytes.startsWith('0xa9059cbb'+'0'.repeat(24)))return refusal('This entry is not a supported ARB transfer.');
  const recipient='0x'+bytes.slice(34,74), value=BigInt('0x'+bytes.slice(74));
  if(!value||recipient==='0x'+'0'.repeat(40))return refusal('The amount or recipient is not a supported payment.');
  return {i,recipient,value:amount(value)};
 });
 return {safe:d.meta.createdFromSafeAddress.toLowerCase(),rows};
}
export function validateReceipts(ledger,receipts) {
 if(!ledger||!Array.isArray(ledger.entries))throw Error('Choose a receipt history file.');
 for(const row of ledger.entries){
  if(!isString(hash,row?.tx)||!Number.isSafeInteger(row.log))throw Error('The receipt file contains an invalid transaction reference.');
  const data=receipts.get(row.tx.toLowerCase());
  const onchain=data?.logs?.find(x=>x.log===row.log);
  if(data?.chain!==42161||!onchain||onchain.token!==String(row.token).toLowerCase()||onchain.from!==String(row.from).toLowerCase()||onchain.to!==String(row.to).toLowerCase()||BigInt(onchain.baseUnits)!==units(row.amount))
   throw Error('Public receipt does not match the provided history: '+row.tx.slice(0,12)+'… / log '+row.log+'.');
 }
 return true;
}
export function preflight(approvals,history,draft,mapping,{complete=false,verified=false,stage=4}={}) {
 const parsed=parseDraft(draft);
 if(String(approvals?.treasury).toLowerCase()!==parsed.safe)throw Error('The Safe in the batch does not match the approval file.');
 if(!Array.isArray(mapping)||mapping.length!==parsed.rows.length)throw Error('Link each transfer to an approval before reviewing.');
 if(history?.historyThrough!==true)complete=false;
 const hist=review(approvals,{...history,historyThrough:complete&&verified},stage);
 const approved=new Map(approvals.approvals.map(a=>[a.id,a]));
 const historic=new Map(hist.rows.map(a=>[a.id,a]));
 const proposedTotals=new Map();
 const mappingsOk=new Map();
 for(const row of parsed.rows){
  if(row.reason)continue;
  const id=mapping[row.i], a=approved.get(id);
  if(!a||a.recipient?.toLowerCase()!==row.recipient)continue;
  mappingsOk.set(row.i,true);
  proposedTotals.set(id,(proposedTotals.get(id)||0n)+units(row.value));
 }
 const rows=parsed.rows.map(row=>{
  const id=mapping[row.i], a=approved.get(id);
  const item={id:id||'No approved payment selected',amount:row.value||null,recipient:row.recipient||null,i:row.i,evidence:[]};
  const answer=(status,why,more={})=>({...item,status,why,...more});
  if(row.reason)return answer('Can’t verify',row.reason);
  if(!a)return answer('Can’t verify','Select the exact approved payout or payment period. A wallet address alone is not enough.');
  if(!a.recipient)return answer('Can’t verify','The approval does not name a trusted payout wallet.');
  if(!mappingsOk.has(row.i))return answer('Doesn’t match approval','The batch sends to a different wallet than the one in the selected approval.');
  const h=historic.get(id), total=proposedTotals.get(id), expected=units(a.amount);
  if(total>expected)return answer('Would exceed approval','Transfers linked to this approval total '+amount(total)+' ARB; only '+a.amount+' ARB was approved.');
  if(h?.paid==null)return answer('Can’t verify','The prior receipts or complete history confirmation for this payout are missing or inconsistent.');
  const paid=units(h.paid)-units(h.refunded), leftover=expected-paid;
  const detail={evidence:h.evidence,approved:a.amount,priorNet:amount(paid)};
  if(paid>=expected)return answer('Would pay twice','The selected approval has already been paid. Do not count this as a new obligation.',detail);
  if(total>leftover)return answer('Would exceed approval','Only '+amount(leftover)+' ARB remains on this approval, less than the prepared payment.',detail);
  if(total<leftover)return answer('Doesn’t match approval','The prepared total does not match the remaining amount on the selected approval.',detail);
  return answer('Matches supplied approval','The payment matches the remaining balance in the history you supplied.',detail);
 });
 return {safe:parsed.safe,rows};
}

