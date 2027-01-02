import {useState} from 'react';

type Farm = {questId:number;phase:number;count:number;maxTrials:number;offline:boolean;
  attacker?:number;jpEnemyHashes?:Record<string,string>};
export type BattleRequest = {kind:'battle';name:string;hash:string;options:{count:number;automatic:boolean;stopOnBondMax?:boolean}};
type GrandCost = {ap:number;stormPods:number};

function valid(n:number, max:number) {return Number.isSafeInteger(n)&&n>0&&n<=max}

// A blank manual entry stays invalid. Only the explicit automatic mode omits the limit.
export function manualLimit(value:string|undefined,max:number) {
  if(value===undefined)return undefined;
  return /^[1-9][0-9]*$/.test(value)&&valid(Number(value),max)?Number(value):NaN;
}

export function FarmLimit({name,value,change,max,suggested,hint,disabled}:{
  name:string;value?:string;change:(v:string|undefined)=>void;max:number;suggested?:number;hint:string;disabled?:boolean;
}) {
  const auto=value===undefined;
  const invalid=Number.isNaN(manualLimit(value,max));
  return <div className="bx-tools bx-limit">
    {auto?<span><b>{name} · 自动</b>　{hint}</span>:
      <label>{name} <input inputMode="numeric" value={value} placeholder={`1～${max}`} aria-invalid={invalid}
        disabled={disabled} onChange={e=>change(e.target.value)}/></label>}
    <button type="button" className="button" disabled={disabled}
      onClick={()=>change(auto?(suggested===undefined?'':String(suggested)):undefined)}>
      {auto?'手动设置':'恢复自动'}
    </button>
    {invalid&&<small role="alert">请输入 1～{max} 的整数，或恢复自动。</small>}
  </div>;
}

export function grandBudget(cost:GrandCost,count:number,maxStormPods:number,maxAP?:number) {
  if(!valid(count,999)||!valid(cost.ap,99999)||![0,1].includes(cost.stormPods))
    return '请重新核对冠位关卡和场次。';
  if(maxAP!==undefined&&(!valid(maxAP,99999)||maxAP<cost.ap*count))
    return `自然 AP 上限不足，计划 ${count} 场共需 ${cost.ap*count} AP。`;
  if(cost.stormPods&&(!valid(maxStormPods,999)||maxStormPods<cost.stormPods*count))
    return `本关每场强制消耗 ${cost.stormPods} 个风暴罐，请为 ${count} 场填写足够的上限。`;
  return '';
}

// Only the quest determines the class and only the saved preset determines the bond effect.
export function rotationOptions(farm:Farm) {
  const {questId,phase,count,maxTrials,offline,attacker,jpEnemyHashes}=farm;
  return {questId,phase,count,maxTrials,offline,...(attacker?{attacker}:{}),...(jpEnemyHashes?{jpEnemyHashes}:{})};
}

function StormBudget({value,set}:{value:string;set:(n:string)=>void}) {
  return <label>风暴罐上限<input type="number" min={0} max={999} value={value}
    onChange={e=>set(e.target.value)}/></label>;
}

function CopyParameters({request}:{request:string}) {
  const [notice,setNotice] = useState('');
  async function copy() {
    try {await navigator.clipboard.writeText(request);setNotice('已复制当前预检参数')}
    catch {setNotice('请手动复制下方参数')}
  }
  return <>
    <textarea aria-label="预检参数" readOnly value={request} onFocus={e=>e.target.select()}/>
    <div className="bx-tools"><button type="button" className="button" onClick={copy}>复制预检参数</button>
      {notice&&<small role="status">{notice}</small>}</div>
  </>;
}

// The fixed job uses the exact saved project hash. It never starts a job in the web editor.
export function GrandBattle({saved,cost}:{saved:BattleRequest;cost:GrandCost}) {
  const [pods,setPods]=useState('0');
  const issue=grandBudget(cost,saved.options.count,Number(pods));
  const request=JSON.stringify({...saved,options:{...saved.options,
    ...(cost.stormPods?{maxStormPods:Number(pods)}:{})}},null,2);
  return <details className="bx-weekly">
    <summary>固定队伍自动出击 · 生成 MCP 预检参数</summary>
    <div className="bx-card">
      <small>从目标关卡助战选择页开始，满绊即停。计划 {saved.options.count} 场，共需 {cost.ap*saved.options.count} AP。请先把参数交给项目 MCP 的 preview_job 核对作业和消耗。</small>
      {!!cost.stormPods&&<div className="bx-fields"><StormBudget value={pods} set={setPods}/></div>}
      {issue?<small className="bx-warn">{issue}</small>:<CopyParameters key={request} request={request}/>}
    </div>
  </details>;
}

export function FarmAutomation({disabled,cost,farm,grand,stageAP}:{
  disabled:boolean;cost?:number;farm?:Farm;grand?:GrandCost;stageAP?:number;
}) {
  const [task,select] = useState('weekly');
  const [runs,setRuns] = useState('1');
  const [ap,setAP] = useState<string>();
  const [pods,setPods] = useState('0');
  const [rotation,setRotation] = useState('reserve');
  const kind = grand?'farm_rotate':task;
  const weekly = kind==='weekly';
  const unit=grand?.ap??stageAP;
  const total=!weekly&&farm&&unit!==undefined&&valid(unit,99999)&&valid(farm.count,999)?unit*farm.count:undefined;
  const cap=manualLimit(ap,99999);
  const issue=total!==undefined&&total>99999?'本批需要超过 99999 AP，请减少场数。':
    total!==undefined&&cap!==undefined&&cap<total?`还差 ${total-cap} AP，请减少场数或调整上限。`:
    grand&&farm?grandBudget(grand,farm.count,Number(pods)):'';
  const ready = !issue&&(cost===undefined||valid(cost,300))&&!Number.isNaN(cap)&&(weekly ? valid(Number(runs),999) :
    farm&&valid(farm.count,999)&&valid(farm.maxTrials,100)&&valid(farm.phase,999)&&valid(farm.questId,2147483647));
  const request = JSON.stringify({kind, options:{...(weekly?{count:Number(runs),weeklyStrategy:'native'}:farm&&rotationOptions(farm)),
    maxAP:cap, rotation, costLimit:cost,...(grand?.stormPods?{maxStormPods:Number(pods)}:{})}},null,2);
  return <details className="bx-weekly">
    <summary>{grand?'冠位满绊轮换':'自动周常与满绊轮换'} · 生成 MCP 预检参数</summary>
    <fieldset className="bx-card" disabled={disabled}>
      {grand&&farm&&<small>计划 {farm.count} 场，共需 {farm.count*grand.ap} AP、{farm.count*grand.stormPods} 个风暴罐。轮换只按本人登记预设重新配队。请先核对三槽礼装和羁绊效果。</small>}
      <div className="bx-fields">
        {!grand&&<label>自动任务<select value={kind} onChange={e=>select(e.target.value)}>
          <option value="weekly">自动周常</option><option value="farm_rotate">同关 BOX 轮换</option>
        </select></label>}
        {weekly&&<label>周常场数上限<input type="number" min={1} max={999} value={runs}
          onChange={e=>setRuns(e.target.value)}/></label>}
        {!!grand?.stormPods&&<StormBudget value={pods} set={setPods}/>}
        <label>满绊处理<select value={rotation} onChange={e=>setRotation(e.target.value)}>
          <option value="reserve">保留战斗核心，核心满绊即停</option>
          <option value="replan">允许重新选择战斗核心</option>
        </select></label>
      </div>
      <FarmLimit name="自然 AP 上限" value={ap} change={setAP} max={99999}
        suggested={total!==undefined&&total<=99999?total:undefined}
        hint={weekly?'预检时按候选关卡的最高单场 AP × 场数计算。':
          total===undefined?'预检时按实际关卡与场数计算。':`${unit} AP × ${farm!.count} 场 = ${total} AP`}/>
      {cap!==undefined&&total!==undefined&&<small>本批预计消耗 {total} AP。</small>}
      <small>{weekly?'自动读取本周快照和最近复核进度，缺项用 OCR 补读，战后按游戏实际进度重新选本。冬木、奥尔良和初级日常使用原生自动战斗，离线选本的日期、手填数量和候选限制不参与执行。':
        farm?'沿用上方关卡、计划场数和试算条件。每次换人后重新回放，指定打手仍会保留。':'请先在上方核对关卡和敌方样本。'}</small>
      <small>保留手动修正。满足通关条件后，在 COST 上限内优先为自有从者配备羁绊加成礼装。满绊以游戏结算为准。</small>
      <small>从国服终端首页启动。把参数交给项目 MCP 的 preview_job 核对账号和预算。启动后会另存作业、调整队伍并消耗自然 AP。</small>
      {issue&&<small className="bx-warn">{issue}</small>}
      {ready&&<CopyParameters key={request} request={request}/>}
    </fieldset>
  </details>
}
