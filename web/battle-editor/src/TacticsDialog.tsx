import {useEffect,useState} from 'react';
import {Modal} from './EditorModal';
import {api} from './api';
import type {Json} from './model';
import {Choice,Flag,List,NumberBox,TurnRule} from './TacticsRules';
import {editRule,limitsOf,policyOf,refillNames,setTactics,type Limits} from './tacticsModel';
import './tactics.css';

const classes={saber:'剑',archer:'弓',lancer:'枪',rider:'骑',caster:'术',assassin:'杀',berserker:'狂',extra:'其他'};
const layers={cn:'国服',jp:'日服'};

function Report({report}:{report:Json}){
 return <section aria-live="polite">
  <strong>本机模板检查 · {report.templates.filter((i:Json)=>i.ok).length} / {report.templates.length} 可用</strong>
  {report.templates.map((item:Json)=><p key={item.path} className={item.ok?'tr-good':'tr-warn'}><code>config/Tactics/{item.path}</code>　{item.ok?item.width+' × '+item.height:item.reason}</p>)}
  {report.blockers.filter((message:string)=>!report.templates.some((item:Json)=>message.endsWith(' '+item.path))).map((message:string)=><p key={message} className="tr-warn">{message}</p>)}
  {!report.ready&&<p className="muted">请在执行前解决以上问题。更换模板后请重启 Agent。</p>}
 </section>;
}

function checkDraft(data:Json,rules:Json|null,signal?:AbortSignal){
 const next=structuredClone(data);
 setTactics(next,rules);
 return api('/tactics/check','POST',{data:next},signal);
}

export function TacticsDialog({data,count,turn,onClose,onApply}:{data:Json;count:number;turn:number;onClose:()=>void;onApply:(rules:Json|null)=>void}){
 const original=data.delegate?.maaTactics;
 const [rules,setRules]=useState<Json>(()=>structuredClone(original??{}));
 const [target,setTarget]=useState('turns-'+Math.min(turn,Math.max(count-1,0)));
 const [report,setReport]=useState<Json|null>(null);
 const [state,setState]=useState<'loading'|'invalid'|'ready'>('loading');
 const [error,setError]=useState('');
 const [busy,setBusy]=useState(false);
 useEffect(()=>{
  const controller=new AbortController();
  checkDraft(data,original??null,controller.signal).then(r=>{
   setReport(r);
   setState(r.validation.issues.some((i:Json)=>i.code==='invalid_tactics')?'invalid':'ready');
  }).catch(e=>{if(!controller.signal.aborted){setError(e.message);setState('invalid');}});
  return ()=>controller.abort();
 },[data,original]);
 const change=(next:Json)=>{setReport(null);setError('');setRules(next);};
 const modified=JSON.stringify(rules)!==JSON.stringify(original??{});
 const close=()=>{if(!modified||window.confirm('放弃本次尚未应用的策略编辑？'))onClose();};
 async function check(apply:boolean){
  setBusy(true);setError('');
  try{
   const r=await checkDraft(data,rules);setReport(r);
   const invalid=r.validation.issues.find((i:Json)=>i.code==='invalid_tactics');
   if(invalid)setError(invalid.message);
   else if(apply)onApply(rules);
  }catch(e){setError((e as Error).message);}finally{setBusy(false);}
 }
 const [scope,indexText]=target.split('-') as ['turns'|'extra',string];
 const index=Number(indexText);
 const grand=rules.grand;
 const waves:number[]=Array.isArray(rules.waves)?rules.waves:[];
 const hasExtra=(data.actions??[]).some((a:Json)=>a?.maaExtraTurns?.length);
 const disabled=busy||state!=='ready'||!count||hasExtra;
 return <Modal title="动态策略与模板" wide onClose={close} closeDisabled={busy}>
  <div className="modal-content tr-panel">
   <p>动态策略随作业保存。每面分配主回合，清面后跳过余下回合。需要额外攻击时使用该面的补刀策略。</p>
   {!count&&<p className="tr-warn">请先在回合逻辑中添加主回合。</p>}
   {hasExtra&&<p className="tr-warn">当前方案已设旧版额外回合，使用动态策略前请先移除。</p>}
   {state==='invalid'&&<p className="tr-warn">当前策略格式异常。可在“检查与保存”中编辑原始 JSON，原有字段会保留。</p>}
   {state==='loading'&&<p role="status">正在读取策略…</p>}
   {state==='ready'&&count>0&&!hasExtra&&<fieldset disabled={busy}>
    <section>
     <div className="tr-row">
      <strong>{count} 个主回合</strong>
      <Flag label="按波次执行" value={waves.length>0} onChange={active=>{
       if(!active&&rules.extra?.length&&!window.confirm('关闭波次会移除本策略的补刀设置，继续？'))return;
       setTarget('turns-0');change({...rules,waves:active?[count]:undefined,extra:undefined,borrowLast:undefined});
      }}/>
      {!!waves.length&&<Flag label="末面可借用后续回合" value={rules.borrowLast} onChange={borrowLast=>change({...rules,borrowLast})}/>}
      <Flag label="冠位阵容" value={!!grand} onChange={active=>change({...rules,grand:active?{class:'archer',main:1}:undefined})}/>
     </div>
     {!!waves.length&&<div className="tr-row">
      {waves.map((n,i)=><NumberBox key={i} label={'第 '+(i+1)+' 面'} value={n} max={100} onChange={x=>change({...rules,waves:waves.map((m,j)=>i===j?x:m)})}/>)}
      <button className="text-button" disabled={waves.length>=30} onClick={()=>change({...rules,waves:[...waves,1]})}>＋ 增加一面</button>
      <button className="text-button" disabled={waves.length<=1} onClick={()=>{
       if(rules.extra?.[waves.length-1]&&!window.confirm('同时移除末面的补刀配置？'))return;
       setTarget('turns-0');change({...rules,waves:waves.slice(0,-1),extra:rules.extra?.slice(0,waves.length-1)});
      }}>移除末面</button>
      {waves.reduce((sum,n)=>sum+n,0)!==count&&<span className="tr-warn">回合总数应为 {count}</span>}
     </div>}
     {grand&&<div className="tr-row">
      <Choice label="职阶" value={grand.class} options={classes} onChange={v=>change({...rules,grand:{...grand,class:v}})}/>
      <NumberBox label="主冠位初始号位" min={1} max={6} value={grand.main} onChange={main=>change({...rules,grand:{...grand,main}})}/>
      <Flag label="指定副冠位" value={grand.second!==undefined} onChange={active=>change({...rules,grand:{...grand,second:active?(grand.main===1?2:1):undefined}})}/>
      {grand.second!==undefined&&<NumberBox label="副冠位初始号位" min={1} max={6} value={grand.second} onChange={second=>change({...rules,grand:{...grand,second}})}/>}
     </div>}
    </section>
    <div className="tr-row">
     <Choice label="编辑策略" value={target} options={Object.fromEntries([
      ...Array.from({length:count},(_,i)=>['turns-'+i,'主回合 '+(i+1)]),
      ...waves.map((_,i)=>['extra-'+i,'第 '+(i+1)+' 面补刀'])
     ])} onChange={setTarget}/>
     <button className="text-button" onClick={()=>{if(window.confirm('清空当前回合的动态策略？'))change(editRule(rules,scope,index,{}));}}>清空本回合</button>
    </div>
    <p className="muted">号位指当前前排，成员按开场 1～6 号位绑定。空条件直接执行。手牌和出卡均按方案顺序匹配，模板名不含 .png。</p>
    <TurnRule value={rules[scope]?.[index]??{}} onChange={next=>change(editRule(rules,scope,index,next))}/>
    <details><summary>查看将写入作业的规则</summary><pre>{JSON.stringify(rules,null,2)}</pre></details>
   </fieldset>}
   {report&&<><Report report={report}/><p className="muted">草稿检查不读取本机授权。正式作业的令咒额度、掉落和恢复模板请在“本机额度与模板”核对。</p></>}
  </div>
  {error&&<p role="alert" className="tr-error">{error}</p>}
  <div className="modal-bottom">
   <button className="text-button" disabled={busy||original==null} onClick={()=>{if(window.confirm('从当前草稿移除整套动态策略？'))onApply(null);}}>移除整套策略</button>
   <button className="button" disabled={disabled} onClick={()=>void check(false)}>检查模板和规则</button>
   <button className="button primary" disabled={disabled} onClick={()=>void check(true)}>校验并应用到草稿</button>
  </div>
 </Modal>;
}

function LimitFields({draft:d,change,layer}:{draft:Limits;change:(draft:Limits)=>void;layer:string}){
 const refillOrder=[...new Set([...Object.keys(d.refills),...Object.keys(refillNames)])];
 const recovery=d.recovery;
 return <>
  <section>
   <div className="tr-row"><strong>资源额度 · 每次周回任务重新计数</strong>
    <button className="text-button" onClick={()=>change({...d,refills:{},seals:0,flames:[],flameLimits:{}})}>清零全部消耗额度</button>
   </div>
   <Flag label="保护苹果库存，禁用圣晶石与批量补体" value={!!d.refillReserves}
    onChange={active=>change({...d,refills:{...d.refills,colorful:0},refillReserves:active?{gold:100,silver:100,blue:0,copper:0}:undefined})}/>
   {d.refillReserves?<><p>仅在两次库存读数一致且超过保留量时使用一个。按金、银、青铜、赤铜的顺序检查已启用的额度。读数不明即停。</p>
    <div className="tr-row">{['gold','silver','blue','copper'].map(k=><NumberBox key={k} label={refillNames[k]+'至少保留'} max={999999}
      value={d.refillReserves?.[k]??0} onChange={n=>change({...d,refillReserves:{...d.refillReserves,[k]:n}})}/>)}</div></>
    :<p>按下列顺序尝试补体，次数按确认操作计。圣晶石会消耗付费资源。令咒仅限国服充能与回复。</p>}
   <div className="tr-row">{(d.refillReserves?['gold','silver','blue','copper']:refillOrder).map((key,i)=><div className="tr-row" key={key}>
    <NumberBox label={refillNames[key]} value={d.refills[key]??0} max={9999} onChange={n=>change({...d,
      ...(d.refillReserves?{refillReserves:{...d.refillReserves,[key]:d.refillReserves[key]??0}}:{}),
      refills:Object.fromEntries(refillOrder.map(k=>[k,k===key?n:d.refills[k]??0]))})}/>
    {!d.refillReserves&&<button className="text-button" disabled={!i} onClick={()=>{
     const order=refillOrder.slice();[order[i],order[i-1]]=[order[i-1],order[i]];
     change({...d,refills:Object.fromEntries(order.map(k=>[k,d.refills[k]??0]))});
    }}>提前</button>}
   </div>)}
    <NumberBox label="令咒" value={d.seals} max={3} onChange={seals=>change({...d,seals})}/>
   </div>
  </section>
  <section>
   <strong>梦火 · 同时限制自有从者和号位</strong>
   <div className="tr-row">
    {Array.from({length:6},(_,i)=><NumberBox key={i} label={String(i+1)+' 号位次数'} max={5} value={d.flameLimits[i+1]??0}
     onChange={n=>change({...d,flameLimits:{...d.flameLimits,[i+1]:n}})}/>)}
   </div>
   <List<[string,number]> label="从者" value={d.flames} initial={()=>['',11]} onChange={flames=>change({...d,flames})}
    render={([id,n],set)=><div className="tr-row">
     <label>从者 ID<input value={id} onChange={e=>set([e.target.value,n])}/></label>
     <NumberBox label="目标羁绊等级" value={n} min={11} max={15} onChange={x=>set([id,x])}/>
    </div>}/>
  </section>
  <section>
   <strong>掉落停止 · 任一可见图标累计达标即停止</strong>
   <List<[string,number]> label="掉落目标" value={d.drops} initial={()=>['',1]} onChange={drops=>change({...d,drops})}
    render={([name,n],set)=><div className="tr-row">
     <label>图标名<input placeholder="例如 ce5" value={name} onChange={e=>set([e.target.value,n])}/></label>
     <NumberBox label="累计图标数" value={n} min={1} max={9999} onChange={x=>set([name,x])}/>
    </div>}/>
  </section>
  <section>
   <div className="tr-row">
    <Flag label="失败后允许重启应用一次" value={!!recovery} onChange={active=>change({...d,recovery:active?{layer,launcher:true}:undefined})}/>
    {recovery&&<>
     <Choice label="应用区服" options={layers} value={recovery.layer} onChange={v=>change({...d,recovery:{...recovery,layer:v}})}/>
     <Flag label="闪退到桌面" value={recovery.launcher} onChange={launcher=>change({...d,recovery:{...recovery,launcher}})}/>
     <Flag label="加载卡死" value={recovery.frozenSeconds!==undefined} onChange={v=>change({...d,recovery:{...recovery,frozenSeconds:v?90:undefined}})}/>
     {recovery.frozenSeconds!==undefined&&<NumberBox label="静止秒数" min={45} max={600} value={recovery.frozenSeconds} onChange={frozenSeconds=>change({...d,recovery:{...recovery,frozenSeconds}})}/>}
    </>}
   </div>
  </section>
 </>;
}

export function PolicyDialog({source,onClose,onSave}:{source:{name:string;hash:string};onClose:()=>void;onSave:()=>void}){
 const [layer,setLayer]=useState('cn');
 const [info,setInfo]=useState<Json|null>(null);
 const [draft,setDraft]=useState<Limits>(()=>limitsOf(null));
 const [pending,setPending]=useState<Json|null>(null);
 const [error,setError]=useState('');
 const [busy,setBusy]=useState(false);
 const [reviewed,setReviewed]=useState(false);
 const [modified,setModified]=useState(false);
 const close=()=>{if(!modified||window.confirm('放弃尚未绑定的本机额度修改？'))onClose();};
 useEffect(()=>{
  const controller=new AbortController();
  api('/tactics/inspect','POST',{name:source.name,expectedHash:source.hash,layer},controller.signal).then(result=>{
   setInfo(result);setDraft(limitsOf(result.policy));
  }).catch(e=>{if(!controller.signal.aborted)setError(e.message);});
  return ()=>controller.abort();
 },[source,layer]);
 async function submit(){
  setError('');setBusy(true);
  try{
   if(!pending){
    const preview=await api('/tactics/preview','POST',{name:source.name,expectedHash:source.hash,expectedPolicyHash:info!.policyHash,layer,policy:policyOf(draft)});
    setPending(preview);setReviewed(false);
   } else if(reviewed){
    await api('/tactics/policy','PUT',{ticket:pending.ticket,confirm:true});
    onSave();
   }
  }catch(e){setError((e as Error).message);setPending(null);}finally{setBusy(false);}
 }
 return <Modal title="本机额度与模板" wide onClose={close} closeDisabled={busy}>
  <div className="modal-content tr-panel">
   <div className="tr-row">
    <strong>{source.name}</strong><code title={source.hash}>SHA-256 {source.hash.slice(0,12)}…</code>
    {!pending&&!busy&&info&&<Choice label="检查区服" value={layer} options={layers} onChange={v=>{
     if(!modified||window.confirm('切换区服会重新读取本机额度，放弃本次编辑？')){setInfo(null);setModified(false);setLayer(v);}
    }}/>}
   </div>
   <p>额度仅绑定到本机这份作业。分享和另存不复制额度，覆盖作业后须重新确认。此处不会启动战斗。</p>
   {!info&&!error&&<p role="status">正在核对文件…</p>}
   {info&&!pending&&<>
    <p className={info.binding==='current'?'tr-good':'tr-warn'}>{{none:'未绑定本机额度，旧作业沿用原入口设置。',stale:'作业已更改。下方旧额度已失效，请逐项核对。',current:'已绑定当前文件。',invalid:'无法解析本机额度，请先修复配置。'}[String(info.binding)]}</p>
    <Report report={info}/>
    {info.binding!=='invalid'&&<fieldset disabled={busy}>
     <LimitFields draft={draft} layer={layer} change={next=>{setDraft(next);setModified(true);setError('');}}/>
    </fieldset>}
   </>}
   {pending&&<>
    <Report report={pending}/>
    <strong>请核对本次绑定的完整配置</strong>
    <p className="tr-warn">{Object.entries(draft.refills).filter(([,n])=>n>0).map(([k,n])=>refillNames[k]+' '+n+' 次').join('、')||'禁止补体'}　令咒 {draft.seals} 次　梦火号位合计 {Object.values(draft.flameLimits).reduce((a,b)=>a+b,0)} 次</p>
    <pre>{JSON.stringify(pending.policy,null,2)}</pre>
    <Flag label="我已核对作业、资源上限、停止目标与恢复设置" value={reviewed} onChange={setReviewed}/>
   </>}
  </div>
  {error&&<p role="alert" className="tr-error">{error}</p>}
  <div className="modal-bottom">
   {pending?<button disabled={busy} className="button" onClick={()=>setPending(null)}>返回编辑</button>:<span>保存后在下次任务生效</span>}
   <button className="button primary" disabled={!info||info.binding==='invalid'||busy||!!pending&&!reviewed} onClick={()=>void submit()}>{pending?'确认绑定本机额度':'预览额度和模板'}</button>
  </div>
 </Modal>;
}
