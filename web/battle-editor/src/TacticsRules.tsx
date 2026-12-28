import type {Json} from './model';
import type {ReactNode} from 'react';

type Editor<T>={value:T;onChange:(value:T)=>void};
type Field<T>=Editor<T>&{label:string};
type Options=Record<string,string>;
export function NumberBox({label,value,min=0,max,onChange}:Field<number>&{min?:number;max:number}){
 return <label>{label}<input type="number" min={min} max={max} step={1} value={Number.isFinite(value)?value:''} onChange={e=>onChange(e.target.valueAsNumber)}/></label>;
}
export function Choice({label,value,options,onChange}:Field<string>&{options:Options}){
 return <label>{label}<select value={value} onChange={e=>onChange(e.target.value)}>{Object.entries(options).map(([key,text])=><option key={key} value={key}>{text}</option>)}</select></label>;
}
export function Flag({label,value,onChange}:Field<boolean>){
 return <label><input type="checkbox" checked={!!value} onChange={e=>onChange(e.target.checked)}/>{label}</label>;
}

export function List<T>({label,value=[],onChange,initial,render,min=0,max=100,compact=false}:Field<T[]>&{
 initial:()=>T;render:(item:T,change:(item:T)=>void,index:number)=>ReactNode;min?:number;max?:number;compact?:boolean
}){
 function move(index:number){
  const next=value.slice();
  [next[index-1],next[index]]=[next[index],next[index-1]];
  onChange(next);
 }
 return <div className={compact?'tr-list compact':'tr-list'}>
  {value.map((item,index)=><div key={index} className="tr-item">
   <div className="tr-row">
    <strong>{label} {index+1}</strong>
    <button disabled={index===0} className="text-button" onClick={()=>move(index)}>上移</button>
    <button disabled={value.length<=min} className="text-button" onClick={()=>onChange(value.filter((_,i)=>i!==index))}>删除</button>
   </div>
   {render(item,next=>onChange(value.map((it,i)=>i===index?next:it)),index)}
  </div>)}
  <button className="text-button" disabled={value.length>=max} onClick={()=>onChange([...value,initial()])}>＋ 添加{label}</button>
 </div>;
}

const slots=(n:number,optional=false):Options=>({...optional?{'':'不限'}:{},...Object.fromEntries(Array.from({length:n},(_,i)=>[i+1,String(i+1)]))});
function Selector({value:v,onChange}:Editor<Json>){
 function set(key:string,value:unknown){
  const next={...v};
  if(value==='')delete next[key];else next[key]=value;
  onChange(next);
 }
 return <div className="tr-row">
  <Choice label="卡种" value={v.kind??'face'} options={{face:'普通卡',np:'宝具',any:'不限'}} onChange={k=>set('kind',k)}/>
  <Choice label="卡色" value={v.color??''} options={{'':'不限',B:'红',A:'蓝',Q:'绿'}} onChange={k=>set('color',k)}/>
  <Choice label="当前号位" value={v.slot??''} options={slots(3,true)} onChange={k=>set('slot',k&&Number(k))}/>
  <Choice label="初始成员" value={v.member??''} options={slots(6,true)} onChange={k=>set('member',k&&Number(k))}/>
  <Choice label="冠位" value={v.role??''} options={{'':'不限',main:'主',second:'副',grand:'主或副'}} onChange={k=>set('role',k)}/>
  {(['minCrit','maxCrit'] as const).map(k=><label key={k}>{k==='minCrit'?'最低暴击 %':'最高暴击 %'}<input type="number" min={0} max={100} step={1} placeholder="不限" value={v[k]??''} onChange={e=>set(k,e.target.value&&e.target.valueAsNumber)}/></label>)}
  <label>纹章<input placeholder="模板名" value={v.code??''} onChange={e=>set('code',e.target.value)}/></label>
 </div>;
}

function Cards({value,onChange,label}:Field<Json[]>){
 return <List label={label} value={value} onChange={onChange} initial={()=>({slots:[[{}],[{}],[{}]]})}
  render={(row,change)=><>
   <div className="tr-row">
    <Choice label="连携" value={row.chain??'any'} options={{any:'不限',same:'同色',BAQ:'红蓝绿'}} onChange={chain=>change({...row,chain})}/>
    <Flag label="候选顺序优先于暴击" value={row.colorFirst??true} onChange={colorFirst=>change({...row,colorFirst})}/>
    {[0,1].map(i=><Flag key={i} label={String(i+1)+'、'+String(i+2)+' 号普通卡不同从者'} value={row.different?.[i]} onChange={v=>{
     const different=[...(row.different??[false,false])];different[i]=v;change({...row,different});
    }}/>)}
   </div>
   {row.slots.map((items:Json[],i:number)=><List<Json> key={i} compact label={'第 '+(i+1)+' 张候选'} value={items} min={1} max={40} initial={()=>({})}
    onChange={items=>{const slots=[...row.slots];slots[i]=items;change({...row,slots});}}
    render={(item,set)=><Selector value={item} onChange={set}/>}/>)}
   {['include','exclude'].map(k=><List<Json> compact key={k} label={k==='include'?'必含卡':'排除卡'} value={row[k]} max={8} initial={()=>({})}
    onChange={items=>change({...row,[k]:items})} render={(item,set)=><Selector value={item} onChange={set}/>}/>)}
  </>}/>;
}

function Condition({value:v,onChange}:Editor<Json>){
 return <>
  <div className="tr-row"><strong>需同时满足以下条件</strong><Flag label="判断结果取反" value={v.invert} onChange={invert=>onChange({...v,invert})}/></div>
  <List<any[]> compact label="NP 条件" value={v.np} max={6} initial={()=>[1,'>=',100]} onChange={np=>onChange({...v,np})}
   render={([slot,op,n],set)=><div className="tr-row">
    <Choice label="当前号位" value={slot} options={slots(3)} onChange={s=>set([Number(s),op,n])}/>
    <Choice label="NP" value={op} options={{'>=':'≥','<=':'≤'}} onChange={k=>set([slot,k,n])}/>
    <NumberBox label="阈值 %" value={n} max={300} onChange={x=>set([slot,op,x])}/>
   </div>}/>
  {['statuses','ready'].map(k=><List<any[]> compact key={k} label={k==='ready'?'宝具就绪条件':'状态条件'} value={v[k]} max={k==='ready'?3:12}
   initial={()=>[1,k==='ready'?'number':'sleep',true]} onChange={items=>onChange({...v,[k]:items})}
   render={([slot,name,expected],set)=><div className="tr-row">
    <Choice label="当前号位" value={slot} options={slots(3)} onChange={s=>set([Number(s),name,expected])}/>
    {k==='ready'?<Choice label="判断方式" value={name} options={{number:'NP ≥ 100%',card:'宝具卡',gauge:'亮条'}} onChange={n=>set([slot,n,expected])}/>
     :<label>模板名<input value={name} onChange={e=>set([slot,e.target.value,expected])}/></label>}
    <Flag label={k==='ready'?'已就绪':'有此状态'} value={expected} onChange={x=>set([slot,name,x])}/>
   </div>}/>)}
  <Cards label="手牌条件（任一组命中）" value={v.cards} onChange={cards=>onChange({...v,cards})}/>
 </>;
}

const stepTypes={skill:'从者技能',master:'御主技能',enemy:'敌方目标',swap:'换人',spell:'令咒'};
function Steps({value,onChange}:Editor<Json[]>){
 return <List<Json> label="动作" value={value} initial={()=>({skill:1})} onChange={onChange} render={(step,set)=>{
  if(Array.isArray(step.steps))return <section>
   <strong>嵌套条件组</strong>
   <Condition value={step.when??{}} onChange={when=>set({...step,when})}/>
   <Steps value={step.steps} onChange={steps=>set({...step,steps})}/>
  </section>;
  const key=Object.keys(stepTypes).find(k=>k in step)!;
  const target=step.targetMember?'targetMember':step.target?'target':'';
  return <div className="tr-row">
   <Choice label="类型" value={key} options={stepTypes} onChange={k=>set(k==='spell'?{spell:'np',target:1}:{[k]:k==='swap'?[1,4]:1})}/>
   {key==='skill'&&<Choice label="施放者" value={step.member??''} options={{...slots(6),'':'按当前站位'}} onChange={m=>set({...step,member:m?Number(m):undefined,skill:1})}/>}
   {key==='swap'?<>
    <NumberBox label="前排" min={1} max={3} value={step.swap[0]} onChange={n=>set({swap:[n,step.swap[1]]})}/>
    <NumberBox label="候补" min={4} max={6} value={step.swap[1]} onChange={n=>set({swap:[step.swap[0],n]})}/>
   </>:key==='spell'?<Choice label="效果" value={step.spell} options={{np:'充能',heal:'回复'}} onChange={spell=>set({...step,spell})}/>
    :<NumberBox label={key==='enemy'?'敌方号位':key==='skill'&&!step.member?'前排技能序号':'技能序号'} min={1} max={key==='enemy'||(key==='skill'&&!step.member)?9:3} value={step[key]} onChange={n=>set({...step,[key]:n})}/>}
   {!['enemy','swap'].includes(key)&&<>
    <Choice label="指定目标" value={target} options={{...key==='spell'?{}:{'':'无'},target:'当前号位',targetMember:'初始成员'}} onChange={k=>{
     const next={...step};delete next.target;delete next.targetMember;if(k)next[k]=1;set(next);
    }}/>
    {target&&<NumberBox label="目标" min={1} max={target==='target'?3:6} value={step[target]} onChange={n=>set({...step,[target]:n})}/>}
   </>}
  </div>;
 }}/>;
}

export function TurnRule({value:v,onChange}:Editor<Json>){
 const wait=v.wait;
 return <>
  <div className="tr-row">
   <Choice label="补牌模式" value={v.mode??'normal'} options={{normal:'普通',grand:'冠位'}} onChange={mode=>onChange({...v,mode})}/>
   <Flag label="自动换入主冠位" value={v.autoSwap} onChange={autoSwap=>onChange({...v,autoSwap})}/>
   <Flag label="无解时放宽暴击条件" value={v.relaxCrit} onChange={relaxCrit=>onChange({...v,relaxCrit})}/>
   <Flag label="启动前等牌" value={!!wait} onChange={yes=>onChange({...v,wait:yes?{limit:1,when:{}}:undefined})}/>
  </div>
  {wait&&<section>
   <NumberBox label="最多等待回合" value={wait.limit} max={30} onChange={limit=>onChange({...v,wait:{...wait,limit}})}/>
   <Condition value={wait.when} onChange={when=>onChange({...v,wait:{...wait,when}})}/>
   <List<Json[]> label="等待回合动作组" value={wait.controls} initial={()=>[]} max={wait.limit}
    onChange={controls=>onChange({...v,wait:{...wait,controls}})} render={(group,set)=><Steps value={group} onChange={set}/>}/>
  </section>}
  <List<Json> label="条件动作组" value={v.blocks} initial={()=>({when:{},steps:[]})} onChange={blocks=>onChange({...v,blocks})}
   render={(block,set)=><><Condition value={block.when??{}} onChange={when=>set({...block,when})}/><Steps value={block.steps} onChange={steps=>set({...block,steps})}/></>}/>
  <Cards label="出卡方案" value={v.cards} onChange={cards=>onChange({...v,cards})}/>
 </>;
}
