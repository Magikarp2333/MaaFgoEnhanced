const modes = {preset:'按本人预设', auto:'比较两种效果', bond:'原始效果', np50:'初始 NP 50%'};
export type GrandBondMode = keyof typeof modes;

type Equip = {id:number;lv:number;limitBreak:boolean};
type Grand = {
 verified:true;svtId:number;slot:number;bondMode:'bond'|'np50'|'none';
 switchRequired?:boolean;
 baseSquares:number;grandSquares:number;equip1?:Equip;equip2?:Equip;equip3?:Equip;
} | {verified:false};
type TurnAction = {kind:'swap';out:number;in:number} | {kind:'np';actor:number}
 | ({skill:number;target?:number|null} & ({kind:'skill';actor:number} | {kind:'master'}));

function describeAction(action:TurnAction) {
 if(action.kind==='np')return `${action.actor} 号位宝具`;
 if(action.kind==='swap')return `换人 ${action.out} ↔ ${action.in}`;
 const who=action.kind==='master'?'御主':`${action.actor} 号位`;
 const target=action.target==null?'':` 给 ${action.target} 号位`;
 return `${who}技能 ${action.skill}${target}`;
}

// An ordinary quest can have a manual class filter without enabling Grand mechanics.
export function grandSearchOptions(isGrand:boolean, mode:GrandBondMode) {
 return isGrand ? {grandBondMode:mode} : {};
}

// Older quest descriptions mark all Grand quests as previews. Only the
// completed search result can authorize preparing that particular formation.
export function farmEligibility(info?:{grandClass?:string;executionBlocker?:string},
 result?:{grand?:Grand;previewOnly?:boolean;executionBlocker?:string;grandClass?:string}) {
 const isGrand=!!(info?.grandClass||result?.grand||result?.previewOnly);
 const verified=!isGrand||result?.grand?.verified===true;
 const blocker=result?.executionBlocker||info?.executionBlocker;
 const canSave=!!result&&!blocker&&!result.previewOnly
   &&(!isGrand||(result.grand?.verified===true&&result.grand.switchRequired===false));
 return {isGrand,verified,blocker,canSave};
}

export function GrandBondSelector({value,change}:{value:GrandBondMode;change:(mode:GrandBondMode)=>void}) {
 return <label>冠位羁绊礼装效果<select value={value} onChange={e=>change(e.target.value as GrandBondMode)}>
  {Object.entries(modes).map(([key,label])=><option key={key} value={key}>{label}</option>)}
 </select></label>;
}

export function FarmGrandResult({grand,servants,equips,turns=[]}:{
 grand?:Grand;servants:Map<number,string>;equips:Map<number,string>;
 turns?:{turn:number;actions:TurnAction[]}[];
}) {
 if(!grand?.verified)return <p className="bx-warn">仅按职阶试算，未验证伤害。请在「数据导入」中导入含本人冠位登记的完整登录快照。</p>;
 const effect = {bond:'原始效果',np50:'初始 NP 50%',none:'未启用'}[grand.bondMode];
 return <>
  <strong>本人冠位 · {grand.slot} 号位　{servants.get(grand.svtId)??`#${grand.svtId}`}</strong>
  <small>羁绊礼装效果 · {effect}{grand.switchRequired&&<em className="bx-warn">（请在游戏内核对）</em>}　职阶刻痕 {grand.baseSquares} 格　冠位刻痕 {grand.grandSquares} 格</small>
  <div className="bx-party">
   {([grand.equip1,grand.equip2,grand.equip3]).map((equip,index)=><div key={index}>
    <small>{['普通礼装','羁绊礼装','报酬礼装'][index]}</small>
    <b>{equip?(equips.get(equip.id)??`#${equip.id}`):'未装备'}</b>
    {equip&&<small>Lv.{equip.lv} · {equip.limitBreak?'满破':'未满破'}</small>}
   </div>)}
  </div>
  {turns.map(t=><p key={t.turn}><strong>第 {t.turn} 回合（按初始站位）</strong>　{t.actions.map(describeAction).join(' → ')}</p>)}
 </>;
}
