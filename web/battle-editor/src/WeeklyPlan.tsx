import {useState} from 'react';
import {api} from './api';

const labels = {planned:'已纳入', manual:'手动核对', unmatched:'无匹配关卡', done:'已完成'};
type Goal = {id:string; description:string; count:number; remaining:number; status:keyof typeof labels};
type Step = {questId:number; name:string; war:string; phase:number; runs:number; ap:number; contribution:Record<string,number>};
type Plan = {date:string; start:string; end:string; goals:Goal[]; route:Step[]; totalAP:number; totalRuns:number;
  candidateCount:number; status:'partial'|'planned'|'done'|'unavailable'};

export function WeeklyPlan({disabled, select}:{disabled:boolean; select:(step:Step)=>void}) {
  const [day,setDay] = useState('');
  const [war,setWar] = useState('');
  const [allowed,setAllowed] = useState('');
  const [plan,setPlan] = useState<Plan>();
  const [left,setLeft] = useState<Record<string,string>>({});
  const [pending,setPending] = useState(false);
  const [dirty,setDirty] = useState(false);
  const [error,setError] = useState('');
  async function calculate() {
    setPending(true);
    setError('');
    try {
      const ids = allowed.trim() ? allowed.trim().split(/[,，\s]+/).map(Number) : undefined;
      if (ids?.some(id=>!Number.isSafeInteger(id)||id<=0)) throw new Error('请用逗号分隔关卡 ID');
      const remaining = Object.fromEntries(Object.entries(left).map(([key,v])=>{
        if (!/^\d+$/.test(v)) throw new Error('请填写剩余数量，已完成填 0');
        return [key, Number(v)];
      }));
      const result:Plan = await api('/box/weekly','POST',{
        ...(day ? {date:day} : {}), maxWarId:Number(war), questIds:ids, remaining,
      });
      setPlan(result);
      setDay(result.date);
      setLeft(Object.fromEntries(result.goals.map(g=>[g.id,String(g.remaining)])));
      setDirty(false);
    } catch(e) {
      setError(e instanceof Error ? e.message : '无法计算周常路线');
      setDirty(true);
    } finally {setPending(false)}
  }
  return <details className="bx-weekly">
    <summary>御主周常 · 按剩余目标选本</summary>
    <fieldset className="bx-card" disabled={pending||disabled}>
      <small>本地估算已开放的国服 Free 本。默认按全周未完成计算，请核对实际解锁情况和任务进度。</small>
      <div className="bx-fields">
        <label>国服日期（默认今天）<input type="date" value={day} onChange={e=>{
          setDay(e.target.value);setLeft({});setPlan(undefined);setError('');
        }}/></label>
        <label>最大 War ID<input type="number" min={0} max={9999} value={war} placeholder="不限"
          onChange={e=>{setWar(e.target.value);setDirty(true)}}/></label>
        <label>候选 ID（选填）<input value={allowed} placeholder="关卡 ID，逗号分隔"
          onChange={e=>{setAllowed(e.target.value);setDirty(true)}}/></label>
      </div>
      {plan&&<>
        <strong>{plan.start} 至 {plan.end} · 剩余数量</strong>
        {plan.goals.map((g,i)=><label key={g.id} className="bx-goal">
          <span>{i+1}. {g.description} {!dirty&&<small>〔{labels[g.status]}〕</small>}</span>
          <input type="number" aria-label={`任务 ${i+1} 剩余`} value={left[g.id]} min={0} max={g.count}
            onChange={e=>{setLeft({...left,[g.id]:e.target.value});setDirty(true)}}/>
        </label>)}
      </>}
      <div className="bx-tools"><button type="button" className="button" onClick={calculate}>
        {pending?'计算中…':plan?'重新选本':'计算周常路线'}</button>
        {dirty&&plan&&<small>条件已更改，请重新计算。</small>}</div>
      {error&&<p role="alert">{error}</p>}
      {plan&&!dirty&&<>
        {plan.status==='done'?<p role="status">所有任务的剩余数量均为 0。</p>:<>
          {(plan.status==='partial'||plan.status==='unavailable')&&<p className="bx-warn">
            掉落、编队条件或无匹配关卡的任务未计入，请单独核对。</p>}
          {!!plan.route.length&&<strong role="status">可规划目标 · {plan.totalAP} AP / {plan.totalRuns} 场 · 从 {plan.candidateCount} 个关卡中选择</strong>}
          {plan.route.map(step=><div className="bx-line" key={step.questId}>
            <div><b>{step.war} · {step.name} × {step.runs}</b> · {step.ap} AP<br/>
              <small>{step.questId} / 第 {step.phase} 小节 · {plan.goals.map((g,i)=>step.contribution[g.id]?
                `任务 ${i+1} +${step.contribution[g.id]}`:'').filter(Boolean).join('，')}</small></div>
            <button type="button" className="button" onClick={()=>select(step)}>填入配队</button>
          </div>)}
        </>}
      </>}
    </fieldset>
  </details>;
}
