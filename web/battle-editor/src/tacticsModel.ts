import type {Json} from './model';
import type {TurnEdit} from './extraTurns';

export function setTactics(data:Json,rules:Json|null) {
 if(rules!==null){
  data.delegate??={};
  data.delegate.maaTactics=structuredClone(rules);
 } else if(data.delegate)delete data.delegate.maaTactics;
}

/** Position-bound rules follow the main turn. Wave boundaries remain at the same
 * indexes on moves, and expand or shrink with the edited wave on copy/delete. */
export function editTactics(data:Json,edit:TurnEdit,count:number) {
 const rules=data.delegate?.maaTactics;
 if(rules==null)return;
 if(edit.kind==='addExtra')throw new Error('动态策略请在波次内配置补刀。旧版额外回合无法与动态策略同时使用。');
 if(edit.kind!=='add'&&edit.at.extra!==null)return;
 if(edit.kind==='delete'&&count===1)throw new Error('请先在动态策略中移除规则，再删除最后一个主回合。');
 const turns:Json[]=rules.turns??[];
 if(!Array.isArray(turns)||turns.length>count)throw new Error('动态策略与主回合不符，请先核对策略。');
 if(edit.kind==='move'){
  if(turns.length>Math.min(edit.at.parent,edit.to.parent)){
   while(turns.length<=Math.max(edit.at.parent,edit.to.parent))turns.push({});
   turns.splice(edit.to.parent,0,turns.splice(edit.at.parent,1)[0]);
  }
  return;
 }
 if(edit.kind==='duplicate'&&turns[edit.at.parent])turns.splice(edit.at.parent+1,0,structuredClone(turns[edit.at.parent]));
 if(edit.kind==='delete')turns.splice(edit.at.parent,1);
 const waves:number[]=rules.waves??[];
 if(!waves.length)return;
 if(!Array.isArray(waves)||!waves.every(Number.isInteger)||waves.reduce((a,b)=>a+b,0)!==count)throw new Error('请先在动态策略中修正波次分配。');
 let index=waves.length-1;
 if(edit.kind!=='add'){
  let end=0;
  index=waves.findIndex(n=>(end+=n)>edit.at.parent);
 }
 waves[index]+=edit.kind==='delete'?-1:1;
 if(waves[index]>100)throw new Error('每面最多 100 回合，请先调整波次分配。');
}

export function editRule(rules:Json,scope:'turns'|'extra',index:number,turn:Json) {
 const rows=[...(rules[scope]??[])];
 while(rows.length<=index)rows.push({});
 rows[index]=turn;
 return {...rules,[scope]:rows};
}

export type Limits={refills:Record<string,number>;refillReserves?:Record<string,number>;seals:number;flames:[string,number][];flameLimits:Record<string,number>;drops:[string,number][];recovery?:Json};
export const refillNames:Record<string,string>={gold:'金苹果',silver:'银苹果',blue:'蓝苹果',copper:'铜苹果',colorful:'圣晶石'};
export function limitsOf(policy:Json|null):Limits {
 return {
  refills:{...policy?.refills},
  ...(policy?.refillReserves?{refillReserves:{...policy.refillReserves}}:{}),
  seals:policy?.seals??0,
  flames:Object.entries(policy?.flames??{}),
  flameLimits:{...policy?.flameLimits},
  drops:Object.entries(policy?.drops??{}),
  recovery:policy?.recovery?{...policy.recovery}:undefined
 };
}
function unique(pairs:[string,number][],field:string){
 const keys=pairs.map(([key])=>key);
 if(keys.some(key=>!key||key.trim()!==key)||new Set(keys).size!==keys.length)throw new Error(field+'不能为空、含首尾空格或重复。');
 if(field==='从者 ID'&&keys.some(key=>!(/^[1-9][0-9]*$/).test(key)))throw new Error('从者 ID 应为正整数。');
 return Object.fromEntries(pairs);
}
export function policyOf(draft:Limits){
 // Refill order matters to the runtime. Do not sort or merge defaults over a saved priority.
 return {refills:{...draft.refills},...(draft.refillReserves?{refillReserves:{...draft.refillReserves}}:{}),
  seals:draft.seals,flames:unique(draft.flames,'从者 ID'),
  flameLimits:{...draft.flameLimits},drops:unique(draft.drops,'图标名'),...(draft.recovery?{recovery:{...draft.recovery}}:{})};
}
