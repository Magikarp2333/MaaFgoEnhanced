import {useState} from 'react';
import {api} from './api';

const labels = {planned:'已纳入', manual:'手动核对', unmatched:'无匹配关卡', done:'已完成'};
type Goal = {id:string; description:string; count:number; remaining:number; status:keyof typeof labels};
type Step = {questId:number; name:string; war:string; phase:number; runs:number; ap:number; cleared?:boolean; contribution:Record<string,number>};
type Progress = {source:'snapshot'|'partial'|'none'|'stale'|'live'|'manual'; capturedAt?:string;
  ids:string[]; liveIds:string[]; manualIds:string[]; missingIds:string[]};
type Plan = {date:string; start:string; end:string; goals:Goal[]; route:Step[]; totalAP:number; totalRuns:number;
  candidateCount:number; status:'partial'|'planned'|'done'|'unavailable'; progress?:Progress};

function sourceLabel(id:string, progress?:Progress) {
  if (progress?.manualIds.includes(id)) return '手动填写';
  if (progress?.liveIds.includes(id)) return '游戏复核';
  if (progress?.ids.includes(id)) return 'JSON 快照';
  return '按未完成估算';
}

export function WeeklyPlan({disabled, select}:{disabled:boolean; select:(step:Step)=>void}) {
  const [day,setDay] = useState('');
  const [war,setWar] = useState('');
  const [allowed,setAllowed] = useState('');
  const [plan,setPlan] = useState<Plan>();
  // Only explicit edits override the server's latest per-account readings on recalculation.
  const [edits,setEdits] = useState<Record<string,string>>({});
  const [pending,setPending] = useState(false);
  const [dirty,setDirty] = useState(false);
  const [error,setError] = useState('');
  const progress = plan?.progress;
  const missing = plan?.goals.filter(g=>!(g.id in edits)&&(!progress||progress.missingIds.includes(g.id))).length;
  async function calculate(clearEdits=false) {
    setPending(true);
    setError('');
    try {
      const ids = allowed.trim() ? allowed.trim().split(/[,，\s]+/).map(Number) : undefined;
      if (ids?.some(id=>!Number.isSafeInteger(id)||id<=0)) throw new Error('请用逗号分隔关卡 ID');
      const remaining = clearEdits?{}:Object.fromEntries(Object.entries(edits).map(([key,v])=>{
        if (!/^\d+$/.test(v)) throw new Error('请填写剩余数量，已完成填 0');
        return [key, Number(v)];
      }));
      const result:Plan = await api('/box/weekly','POST',{
        ...(day ? {date:day} : {}), maxWarId:Number(war), questIds:ids, remaining,
      });
      setPlan(result);
      setDay(result.date);
      if(clearEdits)setEdits({});
      setDirty(false);
    } catch(e) {
      setError(e instanceof Error ? e.message : '无法计算周常路线');
      setDirty(true);
    } finally {setPending(false)}
  }
  return <details className="bx-weekly">
    <summary>御主周常 · 按剩余目标选本</summary>
    <fieldset className="bx-card" disabled={pending||disabled}>
      <small>从同周的 JSON 快照读取进度，有更新的游戏复核记录时优先使用。手动填写只影响离线选本。</small>
      <div className="bx-fields">
        <label>国服日期（默认今天）<input type="date" value={day} onChange={e=>{
          setDay(e.target.value);setEdits({});setPlan(undefined);setError('');
        }}/></label>
        <label>最大 War ID<input type="number" min={0} max={9999} value={war} placeholder="不限"
          onChange={e=>{setWar(e.target.value);setDirty(true)}}/></label>
        <label>候选 ID（选填）<input value={allowed} placeholder="关卡 ID，逗号分隔"
          onChange={e=>{setAllowed(e.target.value);setDirty(true)}}/></label>
      </div>
      {plan&&<>
        <div className="bx-line">
          <strong>{plan.start} 至 {plan.end} · 剩余数量</strong>
          {progress?.capturedAt&&<small>快照时间 {new Date(progress.capturedAt).toLocaleString()}</small>}
        </div>
        {progress?.source==='stale'&&<small className="bx-warn">快照已过期或不属于所选周次，未采用其中的周常进度。</small>}
        {!!missing&&<small className="bx-warn">缺少 {missing} 项进度。离线按未完成估算，启动自动周常时由 OCR 补读。</small>}
        {plan.goals.map((g,i)=><label key={g.id} className="bx-goal">
          <span>{i+1}. {g.description} {!dirty&&<small>〔{labels[g.status]}〕</small>}
            <small className={g.id in edits?'bx-manual':''}> · {g.id in edits?'手动填写':sourceLabel(g.id,progress)}</small>
          </span>
          <input type="number" aria-label={`任务 ${i+1} 剩余`} value={edits[g.id]??g.remaining} min={0} max={g.count}
            onChange={e=>{setEdits({...edits,[g.id]:e.target.value});setDirty(true)}}/>
        </label>)}
      </>}
      <div className="bx-tools"><button type="button" className="button" onClick={()=>calculate()}>
        {pending?'计算中…':plan?'重新选本':'计算周常路线'}</button>
        {!!Object.keys(edits).length&&<button type="button" className="button" onClick={()=>calculate(true)}>清除手填并重算</button>}
        {dirty&&plan&&<small>条件已更改，请重新计算。</small>}</div>
      {error&&<p role="alert">{error}</p>}
      {plan&&!dirty&&<>
        {plan.status==='done'?<p role="status">所有任务的剩余数量均为 0。</p>:<>
          {(plan.status==='partial'||plan.status==='unavailable')&&<p className="bx-warn">
            掉落、编队条件或无匹配关卡的任务未计入，请单独核对。</p>}
          {!!plan.route.length&&<strong role="status">可规划目标 · {plan.totalAP} AP / {plan.totalRuns} 场 · 从 {plan.candidateCount} 个关卡中选择</strong>}
          {plan.route.map(step=><div className="bx-line" key={step.questId}>
            <div><b>{step.war} · {step.name} × {step.runs}</b> · {step.ap} AP{step.cleared&&' · 快照已通关'}<br/>
              <small>{step.questId} / 第 {step.phase} 小节 · {plan.goals.map((g,i)=>step.contribution[g.id]?
                `任务 ${i+1} +${step.contribution[g.id]}`:'').filter(Boolean).join('，')}</small></div>
            <button type="button" className="button" onClick={()=>select(step)}>填入配队</button>
          </div>)}
        </>}
      </>}
    </fieldset>
  </details>;
}
