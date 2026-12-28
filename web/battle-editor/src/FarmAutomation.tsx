import {useState} from 'react';

type Farm = {questId:number;phase:number;count:number;maxTrials:number;offline:boolean;
  attacker?:number;jpEnemyHashes?:Record<string,string>};

function valid(n:number, max:number) {return Number.isSafeInteger(n)&&n>0&&n<=max}

export function FarmAutomation({disabled,cost,farm}:{disabled:boolean;cost:number;farm?:Farm}) {
  const [kind,select] = useState('weekly');
  const [runs,setRuns] = useState('');
  const [ap,setAP] = useState('');
  const [rotation,setRotation] = useState('reserve');
  const [notice,setNotice] = useState('');
  const weekly = kind==='weekly';
  const ready = valid(cost,300)&&valid(Number(ap),99999)&&(weekly ? valid(Number(runs),999) :
    farm&&valid(farm.count,999)&&valid(farm.maxTrials,100)&&valid(farm.phase,999)&&valid(farm.questId,2147483647));
  const request = JSON.stringify({kind, options:{...(weekly?{count:Number(runs),weeklyStrategy:'native'}:farm),
    maxAP:Number(ap), rotation, costLimit:cost}},null,2);
  async function copy() {
    try {await navigator.clipboard.writeText(request);setNotice('已复制当前预检参数')}
    catch {setNotice('请手动复制下方参数')}
  }
  return <details className="bx-weekly">
    <summary>自动周常与满绊轮换 · 生成 MCP 预检参数</summary>
    <fieldset className="bx-card" disabled={disabled} onChange={()=>setNotice('')}>
      <div className="bx-fields">
        <label>自动任务<select value={kind} onChange={e=>{select(e.target.value);setAP('')}}>
          <option value="weekly">自动周常</option><option value="farm_rotate">同关 BOX 轮换</option>
        </select></label>
        {weekly&&<label>周常场数上限<input type="number" min={1} max={999} value={runs}
          onChange={e=>setRuns(e.target.value)}/></label>}
        <label>自然 AP 上限<input type="number" min={1} max={99999} value={ap} onChange={e=>setAP(e.target.value)}/></label>
        <label>满绊处理<select value={rotation} onChange={e=>setRotation(e.target.value)}>
          <option value="reserve">保留战斗核心，核心满绊即停</option>
          <option value="replan">允许重新选择战斗核心</option>
        </select></label>
      </div>
      <small>{weekly?'自动读取本周快照和最近复核进度，缺项用 OCR 补读，战后按游戏实际进度重新选本。冬木、奥尔良和初级日常使用原生自动战斗，离线选本的日期、手填数量和候选限制不参与执行。':
        farm?'沿用上方关卡、计划场数和试算条件。每次换人后重新回放，指定打手仍会保留。':'请先在上方核对关卡和敌方样本。'}</small>
      <small>配队优先使用已导入的练度和羁绊，保留手动修正。结算时以游戏确认的满绊号位为准。</small>
      <small>从国服终端首页启动。把参数交给项目 MCP 的 preview_job 核对账号和预算。启动后会另存作业、调整队伍并消耗自然 AP。</small>
      {ready&&<><textarea aria-label="预检参数" readOnly value={request} onFocus={e=>e.target.select()}/>
        <div className="bx-tools"><button type="button" className="button" onClick={copy}>复制预检参数</button>
          {notice&&<small role="status">{notice}</small>}</div></>}
    </fieldset>
  </details>
}
