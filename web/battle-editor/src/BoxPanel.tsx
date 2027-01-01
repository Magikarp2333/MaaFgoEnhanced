import {useEffect, useMemo, useState} from 'react';
import {Archive, Check, Pencil, RefreshCw, Search, Swords, X} from 'lucide-react';
import {api} from './api';
import {Avatar} from './Avatar';
import {Modal} from './EditorModal';
import {BoxImport} from './BoxImport';
import {WeeklyPlan} from './WeeklyPlan';
import {FarmAutomation, FarmLimit, GrandBattle, manualLimit, type BattleRequest} from './FarmAutomation';
import {farmEligibility, FarmGrandResult, GrandBondSelector, grandSearchOptions, type GrandBondMode} from './FarmGrand';
import './boxPanel.css';

type Row={id:number;name:string;no?:number;class?:string;image?:string;rarity?:number;
 values:Record<string,number|boolean|number[]>;missing:string[];manual:string[];observed:Record<string,string[]>;
 state?:string;phase?:number;skillIds?:number[];tdId?:number;cnAssumed?:string[]};
const labels:Record<string,string>={lv:'等级',limitCount:'再临',tdLv:'宝具',skillLvs:'主动技能',appendLvs:'追加技能',
 atkFou:'攻击芙芙',hpFou:'生命芙芙',limitBreak:'满破'};
const tabs={servants:'从者',equips:'概念礼装',mysticCodes:'御主礼装',import:'数据导入',quests:'强化进度',plan:'自动配队'};
const grandClasses:Record<string,string>={saber:'剑阶',archer:'弓阶',lancer:'枪阶',rider:'骑阶',caster:'术阶',
 assassin:'杀阶',berserker:'狂阶',ex1:'EXⅠ（尺、仇、月、盾）',ex2:'EXⅡ（他、降、伪、兽）',extra:'EX 合并（EXⅠ与 EXⅡ）'};
type Tab=keyof typeof tabs;
const states:Record<string,string>={completed:'已通关',locked:'锁定',available:'未通关',running:'采集中',partial:'待补扫',complete:'扫描结束',interrupted:'已中断'};
const show=(v:unknown)=> Array.isArray(v)?v.join('/') : typeof v==='boolean'?(v?'是':'否'):String(v??'—');

function Correction({entry,kind,fields,save,close,busy}:{entry:Row;kind:Tab;fields:string[];save:(changes:any)=>void;close:()=>void;busy:boolean}){
 const [changes,set]=useState<Record<string,any>>({});
 const [invalid,setInvalid]=useState('');
 function submit(){
  const data:Record<string,any>={};
  for(const [key,v] of Object.entries(changes)){
   if(v===''){data[key]=null;continue;}
   if(key==='limitBreak'){data[key]=v==='是';continue;}
   const numbers=String(v).trim().split(/[ ,，/／]+/);
   if(numbers.some(n=>!/^\d+$/.test(n))||numbers.length!==(key==='skillLvs'?3:key==='appendLvs'?5:1)){
    setInvalid('请检查'+labels[key]+'，技能等级用 / 分隔。');return;
   }
   data[key]=numbers.length===1?Number(v):numbers.map(Number);
  }
  save(data);
 }
 return <section className="bx-edit"><div className="bx-line"><b>{entry.name}</b><button className="icon" aria-label="关闭修改" onClick={close}><X size={16}/></button></div>
 <p>只修改本机配队覆盖值。留空可撤销该字段的手动修正。未解锁技能填 0。</p>
 <div className="bx-fields">{fields.map(k=>{
  const val=k in changes?changes[k]:k in entry.values?show(entry.values[k]):'';
  const update=(v:string)=>{set({...changes,[k]:v});setInvalid('');};
  return <label key={k}>{labels[k]}{entry.manual.includes(k)?' · 手动':''}
   {k==='limitBreak'?<select value={val} onChange={e=>update(e.target.value)}><option value="">跟随库存</option><option>是</option><option>否</option></select>:
    <input value={val} onChange={e=>update(e.target.value)} placeholder={k==='skillLvs'?'10/10/10':k==='appendLvs'?'0/10/0/0/0':'未确认'}/>}
  </label>})}</div>
 {invalid&&<p role="alert">{invalid}</p>}
 {!!entry.cnAssumed?.length&&<p className="bx-warn">{entry.cnAssumed.join('、')}按国服进度默认强化，尚未确认账号通关。</p>}
 <div className="bx-line"><span>{kind==='servants'&&('技能版本 ID '+(entry.skillIds?.join(' / ')||'基础版本')+' · 宝具版本 ID '+(entry.tdId||'基础版本'))}</span>
 <button className="button primary" disabled={busy||!Object.keys(changes).length} onClick={submit}><Check size={16}/>保存修正</button></div></section>;
}

function Farm({data}:{data:any}){
 const [questId,q]=useState(''),[phase,p]=useState('1'),[cost,c]=useState<string>(),[trials,n]=useState('24'),[count,r]=useState('1');
 const [attacker,a]=useState(''),[offline,o]=useState(false);
 const costLimit=manualLimit(cost,300);
 const accountCost=Number.isSafeInteger(data.costMax)&&data.costMax>0&&data.costMax<=300?data.costMax:undefined;
 const [grandClass,setGrandClass]=useState('');
 const [grandBondMode,setGrandBondMode]=useState<GrandBondMode>('preset');
 const [info,describe]=useState<any>(),[job,change]=useState<any>(),[error,fail]=useState(''),[busy,lock]=useState(false),[saved,store]=useState<BattleRequest>();
 const active=['running','cancelling'].includes(job?.status);
 const names=useMemo(()=>new Map<number,string>(data.servants.map((s:Row)=>[s.id,s.name])),[data]);
 const equips=useMemo(()=>new Map<number,string>(data.equips.map((s:Row)=>[s.id,s.name])),[data]);
 useEffect(()=>{let stop=false;api('/box/current').then(x=>{if(!stop)change(x)}).catch(e=>{if(!stop)fail(e.message)});return()=>{stop=true}},[]);
 useEffect(()=>{
  if(!active)return;
  let stop=false;
  const timer=setTimeout(()=>{api('/box/status','POST',{searchId:job.searchId}).then(x=>{if(!stop)change(x)})
   .catch(e=>{if(!stop){fail(e.message);change(null)}})},900);
  return()=>{stop=true;clearTimeout(timer)};
 },[job,active]);
 function clearResult(){fail('');store(undefined);if(!active)change(null)}
 function reset(){describe(null);setGrandBondMode('preset');clearResult()}
 async function run(op:string){
  if((op==='quest'||op==='search')&&Number.isNaN(costLimit))return;
  lock(true);fail('');
  const options={offline,count:Number(count),costLimit,maxTrials:Number(trials),
    ...(grandClass?{grandClass}:{}),
    ...grandSearchOptions(op==='search'&&!!info?.grandClass,grandBondMode),
    ...(attacker?{attacker:Number(attacker)}:{})};
  try{
   const result=await api('/box/'+op,'POST',['quest','search'].includes(op)?{questId:Number(questId),phase:Number(phase),options}:{searchId:job.searchId});
   if(op==='quest'){describe(result);change(null);store(undefined)}
   else if(op==='save')store(result.request);
   else{change(result);store(undefined)}
  }catch(e:any){fail(e.message)}finally{lock(false)}
 }
 const result=job?.result;
 const {isGrand,verified,blocker,canSave}=farmEligibility(info,result);
 const grandCost={ap:result?.ap??info?.ap,stormPods:result?.stormPods??info?.stormPods};
 const group=info?.grandClass||result?.grandClass||grandClass;
 const farm=info&&['CN','JP'].includes(info.enemySource)?{
   questId:Number(questId), phase:Number(phase), count:Number(count), maxTrials:Number(trials), offline,
   ...(attacker?{attacker:Number(attacker)}:{})
 }:undefined;
 const ok=data.servants.length>=5 && data.coverage.mysticCodes.lv>0;
 return <section className="bx-farm"><div className="bx-line"><h3>Laplace · 国服自动配队</h3><span>{data.engine?'已安装本地引擎':'计算组件缺失'}</span></div>
 <p>先核对关卡，再搜索队伍。国服缺少敌方资料时会自动匹配日服同关同小节。已登记本人冠位时，Laplace 会带入冠位礼装和刻痕回放。试算不会操作模拟器。联网模式会按需请求 Atlas 公开数据。</p>
 <WeeklyPlan key={data.revision} disabled={busy||active} select={step=>{
   q(String(step.questId)); p(String(step.phase)); r(String(step.runs)); setGrandClass(''); reset();
 }}/>
 {!ok&&<p className="bx-warn">需要至少 5 名可用从者及 1 件已登记等级的御主礼装。请先扫描或修正。</p>}
 <fieldset disabled={busy||active} className="bx-fields">
 <label>关卡 ID<input inputMode="numeric" value={questId} placeholder="如 93000002" onChange={e=>{q(e.target.value);reset()}}/></label>
 {([['小节',phase,p,999],['计划场数',count,r,999],['试算上限',trials,n,100]] as const).map(([label,val,update,max])=>
 <label key={label}>{label}<input type="number" min={1} max={max} value={val} onChange={e=>{update(e.target.value);if(update===p)reset();else clearResult()}}/></label>)}
 <label>冠位职阶<select value={grandClass} onChange={e=>{setGrandClass(e.target.value);reset()}}>
  <option value="">按关卡自动</option>{Object.entries(grandClasses).map(([key,label])=><option key={key} value={key}>{label.split('（')[0]}</option>)}
 </select></label>
 {info?.grandClass&&<GrandBondSelector value={grandBondMode} change={mode=>{
  setGrandBondMode(mode);change(null);fail('');store(undefined);
 }}/>}
 <label>指定打手<select value={attacker} onChange={e=>{a(e.target.value);reset()}}><option value="">自动选择</option>{data.servants.map((s:Row)=><option key={s.id} value={s.id}>{s.name} · {s.id}</option>)}</select></label>
 </fieldset>
 <FarmLimit name="队伍 COST 上限" value={cost} change={v=>{c(v);clearResult()}} max={300}
   suggested={accountCost} disabled={busy||active}
   hint={accountCost?`当前账号 ${accountCost}`:'按当前账号匹配，缺少资料时使用 117。'}/>
 {accountCost&&costLimit!==undefined&&costLimit>accountCost&&<small>按账号上限使用 {accountCost} COST。</small>}
 {group&&<small>全队限{grandClasses[group]??group}，含助战和后排。{!isGrand&&grandClass&&'手动指定职阶时不支持自动轮换。'}</small>}
 {info?.grandClass&&grandBondMode==='preset'&&!result&&<small>预设中没有羁绊礼装效果记录时，请指定效果或选择「比较两种效果」。</small>}
 {isGrand&&Number.isInteger(grandCost.ap)&&<small>每场 {grandCost.ap} AP{grandCost.stormPods?' · 强制消耗 1 个风暴罐':''}。自动出击需本人三槽礼装与登记预设一致。</small>}
 {blocker&&<p className="bx-warn">{blocker}</p>}
 <div className="bx-tools"><label><input type="checkbox" checked={offline} disabled={active||busy} onChange={e=>{o(e.target.checked);reset()}}/> 仅用本地资料</label>
 <button className="button" disabled={busy||active||!questId||Number.isNaN(costLimit)} onClick={()=>run('quest')}>核对关卡</button>
 {active?<button className="button" disabled={busy||job.status==='cancelling'} onClick={()=>run('cancel')}>取消搜索</button>:
 <button className="button primary" disabled={busy||(!data.engine&&!info?.grandClass)||!ok||!info||Number.isNaN(costLimit)} onClick={()=>run('search')}><Swords size={15}/>搜索队伍</button>}</div>
 {info&&<div className="bx-card"><strong>{info.name} · {info.waves.length?info.enemySource+' 敌方数据':'无敌方数据'}</strong>{info.waves.map((w:any[],i:number)=><p key={i}>第 {i+1} 波　{w.map(e=>e.name+' '+e.hp.toLocaleString()).join('　')}</p>)}
 {info.enemySource==='JP'&&<small>已自动匹配日服同关同小节的敌方数据。</small>}</div>}
 {!group&&!isGrand&&<FarmAutomation disabled={busy||active} cost={costLimit} farm={farm} stageAP={info?.ap}/>}
 {error&&<p role="alert">{error}</p>}
 {job?.searchId&&<p role="status">已试算 {job.trials} 组
  {verified?<> · 通过 {result?.stats.passed??job.passed} 组</>:(result&&<> · 候选 {result.stats.candidates} 组</>)}
  {' · '}{({running:'搜索中',cancelling:'正在取消',cancelled:'已取消',ready:verified?'回放完成':'试算完成',failed:'未找到可用方案'} as any)[job.status]}</p>}
 {job?.message&&<p role="alert">{job.message}</p>}
 {result&&<div className="bx-card"><h3>{result.questName} · {result.label}</h3>
 <div className="bx-party">{[...result.data.team.onFieldSvts,...result.data.team.backupSvts].map((s:any,i:number)=>
 <div key={i}><small>{i+1} · {s.supportType==='friend'?'助战':i<3?'前排':'后排'}</small><b>{names.get(s.svtId)??s.svtId}</b></div>)}</div>
 {isGrand&&<FarmGrandResult grand={result.grand} servants={names} equips={equips} turns={result.turns}/>}
 {verified&&result.replay.map((w:any)=><p key={w.wave}>第 {w.wave} 波 · 伤害 / 敌方 HP　{w.damage.map((d:any)=>d.damage.toLocaleString()+' / '+d.hp.toLocaleString()).join('　')}</p>)}
 {result.warnings.map((s:string,i:number)=><p className="bx-warn" key={i}>{s}</p>)}
 {isGrand&&!canSave&&!blocker&&<p className="bx-warn">当前方案只能试算。请核对本人冠位预设并重新搜索后再出击。</p>}
 {canSave&&<button className="button primary" disabled={busy||!!saved} onClick={()=>run('save')}>另存已验证作业</button>}
 {saved&&<p role="status">已保存 {saved.name}。请通过原生预检执行。</p>}
 {canSave&&isGrand&&saved&&<GrandBattle saved={saved} cost={grandCost}/>}
 {canSave&&isGrand&&farm&&<FarmAutomation disabled={busy||active} cost={costLimit} farm={farm} grand={grandCost}/>}
 </div>}
 </section>;
}

export function BoxPanel({close}:{close:()=>void}){
 const [data,load]=useState<any>(),[tab,switchTo]=useState<Tab>('servants'),[filter,setFilter]=useState(''),[missing,onlyMissing]=useState(false);
 const [selected,select]=useState<Row>(),[busy,lock]=useState(false),[error,fail]=useState(''),[message,notify]=useState('');
 async function refresh(fields?:any){
  lock(true);fail('');notify('');
  try{
   const next=fields?await api('/box/edit','POST',{revision:data.revision,kind:tab,id:selected!.id,fields}):await api('/box');
   load(next);select(undefined);if(fields)notify('已保存，下一次配队将使用修正值。');
  }catch(e:any){fail(e.message)}finally{lock(false)}
 }
 useEffect(()=>{void refresh()},[]);
 useEffect(()=>{
  if(!data||busy)return;
  let disposed=false;
  const check=async()=>{
   try{
    const reply=await api('/box/account');
    if(disposed||reply.account?.tag===data.account?.tag)return;
    select(undefined);setFilter('');onlyMissing(false);switchTo('servants');
    await refresh();
   }catch(e:any){if(!disposed)fail(e.message)}
  };
  const timer=setInterval(()=>{if(!document.hidden)void check()},4000);
  window.addEventListener('focus',check);
  return()=>{disposed=true;clearInterval(timer);window.removeEventListener('focus',check)};
 },[data,busy]);
 const rows:Row[]=data?.[tab]??[];
 const visible=rows.filter(s=>(!missing||s.missing?.length)&&[s.name,s.no,s.id,s.class].join(' ').toLowerCase().includes(filter.trim().toLowerCase()));
 const fields:string[]=data?.fields[tab]||[];
 return <Modal title="个人 Box" wide onClose={close} closeDisabled={busy}><div className="bx">
 <div className="bx-line"><span><Archive size={15}/> {data?.instance??'读取中'} · <b>{data?.account?.label??'国服 · 未绑定好友 ID'}</b>
 {data?.account&&<small>　{data.account.tag.slice(0,6)} · 上次核验 {new Date(data.account.verifiedAt).toLocaleString()}</small>}
 <br/>{data?.last?.stage==='login'?'最近 JSON 导入':data?.run?states[data.run.status]:'最近扫描'} {data?.last?new Date(data.last.at).toLocaleString():'尚未采集练度'}</span>
 <button className="button" disabled={busy} onClick={()=>refresh()}><RefreshCw size={14}/> 刷新</button></div>
 {error&&<p role="alert">{error}</p>}{message&&<p role="status">{message}</p>}
 {data&&!data.account&&<p className="bx-warn">正在查看原安装目录的记录。请在游戏中确认当前账号，再从「数据导入」核验好友 ID。首次接续原库存请选「首次绑定并接续本机旧库」。</p>}
 {data&&<><div className="bx-tabs">{(Object.keys(tabs) as Tab[]).map(k=><button key={k} disabled={busy} aria-pressed={tab===k}
 onClick={()=>{switchTo(k);setFilter('');onlyMissing(false);select(undefined);notify('');fail('')}}>{tabs[k]} {k==='plan'||k==='import'?'':k==='mysticCodes'?data.coverage[k].lv:data[k].length}</button>)}</div>
 {tab==='import'?<BoxImport data={data} refresh={refresh}/>:tab==='plan'?<Farm data={data}/>:<>
 {tab==='quests'&&<p className="bx-warn">自动扫描已跳过强化本和幕间。已开放的强化默认生效，现有账号记录优先。下表仅列实际读取的关卡。</p>}
 {data.run?.issues&&Object.keys(data.run.issues).length>0&&<details><summary>部分页面需补扫</summary>{Object.entries(data.run.issues).map(([k,v])=><p key={k}>{k} · {String(v)}</p>)}</details>}
 {tab!=='quests'&&<div className="bx-metrics">{fields.map(k=><div key={k}><small>{labels[k]}</small><strong>{data.coverage[tab][k]} <small>/ {rows.length}</small></strong><progress max={rows.length||1} value={data.coverage[tab][k]}/></div>)}</div>}
 <div className="bx-tools"><Search size={16}/><input aria-label="搜索 Box" value={filter} onChange={e=>setFilter(e.target.value)} placeholder="名称、职阶或编号"/>
 {tab!=='quests'&&<label><input type="checkbox" checked={missing} onChange={e=>onlyMissing(e.target.checked)}/> 仅看缺项</label>}<small>共 {visible.length} 项</small></div>
 {selected&&<Correction key={tab+selected.id} entry={selected} kind={tab} fields={fields} save={refresh} busy={busy} close={()=>select(undefined)}/>}
 <div className="bx-list"><table><thead><tr><th>名称</th>{tab==='quests'?<><th>状态</th><th>已确认进度</th></>:fields.map(f=><th key={f}>{labels[f]}</th>)}<th/></tr></thead>
 <tbody>{visible.map(r=><tr key={r.id}><td><div className="bx-name">{tab!=='quests'&&<Avatar item={r}/>}<div><b>{r.name}</b><small>{r.id}{r.manual?.length?' · 已修正':''}{!!r.cnAssumed?.length&&<span title={r.cnAssumed.join('、')+'按国服进度默认强化'}> · 国服推定</span>}</small></div></div></td>
 {tab==='quests'?<><td>{states[r.state!]??'未知'}</td><td>{r.phase||'—'}</td></>:fields.map(k=><td key={k} title={r.manual.includes(k)?'手动修正':r.observed[k]?.join(' · ')||'库存或导入数据'} className={r.manual.includes(k)?'bx-manual':r.missing.includes(k)?'bx-null':''}>{show(r.values[k])}</td>)}
 <td>{tab!=='quests'&&<button className="icon" disabled={busy} aria-label={'修正'+r.name} onClick={()=>select(r)}><Pencil size={15}/></button>}</td></tr>)}</tbody></table>
 {!visible.length&&<p className="bx-empty">{rows.length?'没有匹配的条目':tab==='quests'?'暂无账号关卡记录，配队按国服开放进度推定。':'暂无可配队记录。请在「数据导入」中导入本地 JSON 或从模拟器读取。'}</p>}</div>
 <div className="bx-foot">{tab==='quests'?'只显示已识别的任务。列表缺失不代表通关。':'— 表示未确认。紫色为手动修正，保存后优先于扫描。'} {tab==='mysticCodes'?'此处列出图鉴中所有衣服，仅登记等级的衣服参与配队。':''}</div></>}</>}
 </div></Modal>
}
