
(() => {
 const reduced=matchMedia('(prefers-reduced-motion: reduce)'), active=new Map();
 const unset=n=>{active.get(n)?.cancel();active.delete(n);};
 reduced.addEventListener('change',()=>{if(reduced.matches)for(const n of active.keys())unset(n);});
 // D3 Motion's critically damped soft curve with no overshoot, sampled into compositor keyframes.
 const soft=t=>{const f=x=>1-Math.exp(-7*x)*(1+7*x);return f(t)/f(1);};
 const frames=Array.from({length:15},(_,i)=>{const offset=i/14,p=soft(offset);return {offset,opacity:.54+.46*p,transform:'translateY('+(7*(1-p)).toFixed(3)+'px)'};});
 const mark=n=>{
  unset(n);if(n.hidden||reduced.matches||typeof n.animate!=='function')return;
  const a=n.animate(frames,{duration:300,fill:'none'});active.set(n,a);
  a.finished.catch(()=>{}).finally(()=>{if(active.get(n)===a)active.delete(n);});
 };
 for(const id of ['result','report','access-report','preflight-report','ready-result']){
  const n=document.getElementById(id);
  if(n)new MutationObserver(()=>mark(n)).observe(n,{attributes:true,attributeFilter:['hidden']});
 }
 const list=document.getElementById('results');
 if(list)new MutationObserver(()=>{if(list.querySelector('article'))mark(list);}).observe(list,{childList:true});
})();

