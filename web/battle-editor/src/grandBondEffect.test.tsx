import test from 'node:test';
import assert from 'node:assert/strict';
import {renderToStaticMarkup} from 'react-dom/server';
import {farmEligibility, FarmGrandResult, GrandBondSelector, grandSearchOptions} from './FarmGrand';
import {FarmAutomation, FarmLimit, GrandBattle, grandBudget, manualLimit, rotationOptions} from './FarmAutomation';
import type {Json} from './model';
import {grandBondEffect,grandBondEffectLabel,setGrandBondEffect} from './grandBondEffect';

test('farm bond options are confined to Grand quests and start from the preset',()=>{
 const selector=renderToStaticMarkup(<GrandBondSelector value="preset" change={()=>{}}/>);
 for(const mode of ['preset','auto','bond','np50'] as const){
  assert.deepEqual(grandSearchOptions(true,mode),{grandBondMode:mode});
  assert.deepEqual(grandSearchOptions(false,mode),{});
  assert.ok(selector.includes(`value="${mode}"`));
 }
 assert.match(selector,/selected=""[^>]*>按本人预设/);
});

test('Grand damage alone cannot enable fixed sorties or rotation',()=>{
 const info={grandClass:'saber',previewOnly:false};
 const equipped={id:9,lv:100,limitBreak:true};
 const grand={verified:true,slot:2,svtId:100100,bondMode:'np50',switchRequired:false,baseSquares:46,grandSquares:9,
   equip1:equipped,equip2:{...equipped,id:10},equip3:{...equipped,id:11}} as const;
 const result={grand,previewOnly:false};
 assert.equal(farmEligibility(info).canSave,false);
 assert.equal(farmEligibility(info,result).canSave,true);
 assert.equal(farmEligibility(undefined,result).isGrand,true);
 assert.equal(farmEligibility(info,{...result,previewOnly:true}).canSave,false);
 assert.equal(farmEligibility(info,{...result,grand:{...grand,switchRequired:true}}).canSave,false);
 assert.equal(farmEligibility(info,{grand:{verified:false}}).canSave,false);
 assert.equal(farmEligibility({...info,executionBlocker:'已关闭'},result).canSave,false);
 const blocked=farmEligibility(info,{...result,executionBlocker:'缺少预设'});
 assert.equal(blocked.canSave,false);
 assert.equal(blocked.blocker,'缺少预设');
 const filtered=farmEligibility({},{grandClass:'saber'});
 assert.equal(filtered.canSave,true);
 assert.equal(filtered.isGrand,false);
});

test('Grand budgets enforce the full run count and only compulsory storm pods',()=>{
 const cost={ap:40,stormPods:1};
 for(const pods of [-1,0,1,2.5,1000,NaN])assert.match(grandBudget(cost,2,pods,80),/风暴罐/);
 assert.match(grandBudget(cost,2,2,79),/80 AP/);
 assert.equal(grandBudget(cost,2,2,80),'');
 assert.equal(grandBudget(cost,999,999,39960),'');
 assert.equal(grandBudget(cost,2,2),'');
 assert.equal(grandBudget({ap:40,stormPods:0},2,0,80),'');
 assert.ok(grandBudget({ap:40,stormPods:2},2,999,80));
});

test('Grand preflight uses the saved hash or the verified quest and keeps search overrides out of rotation',()=>{
 const saved={kind:'battle',name:'作业.json',hash:'saved-version',options:{automatic:true,count:2,stopOnBondMax:true}} as const;
 const cost={ap:40,stormPods:1};
 const fixed=renderToStaticMarkup(<GrandBattle saved={saved} cost={cost}/>);
 assert.match(fixed,/目标关卡助战选择页/);
 assert.match(fixed,/风暴罐上限/);
 assert.doesNotMatch(fixed,/textarea|start_job/);
 const free=renderToStaticMarkup(<GrandBattle saved={saved} cost={{ap:40,stormPods:0}}/>);
 assert.match(free,/textarea/);
 assert.match(free,/saved-version/);
 assert.match(free,/stopOnBondMax/);
 assert.doesNotMatch(free,/maxStormPods|风暴罐上限|start_job/);
 const farm={questId:94145437,phase:1,count:2,maxTrials:24,offline:true,attacker:100100,jpEnemyHashes:{'94145437':'hash'}};
 const search={...farm,grandClass:'saber',grandBondMode:'auto',maxStormPods:999};
 assert.deepEqual(rotationOptions(search),farm);
 const rotate=renderToStaticMarkup(<FarmAutomation disabled={false} farm={farm} cost={117} grand={cost}/>);
 for(const text of ['冠位满绊轮换','共需 80 AP','风暴罐上限','reserve','replan','国服终端首页'])assert.ok(rotate.includes(text),text);
 assert.doesNotMatch(rotate,/自动周常|textarea|start_job/);
 const ordinary=renderToStaticMarkup(<FarmAutomation disabled={false} farm={farm} cost={117}/>);
 assert.match(ordinary,/自动周常/);
 assert.doesNotMatch(ordinary,/风暴罐上限|冠位满绊轮换/);
});

test('Automatic budgets follow the account and stage while manual inputs must be positive integers',()=>{
 assert.equal(manualLimit(undefined,300),undefined);
 assert.equal(manualLimit('117',300),117);
 for(const invalid of ['','0','-1','05','1.5','1e2','301'])assert.ok(Number.isNaN(manualLimit(invalid,300)));
 const limit={name:'队伍 COST 上限',max:300,hint:'当前账号 111',change:()=>{}};
 const automatic=renderToStaticMarkup(<FarmLimit {...limit}/>);
 assert.match(automatic,/当前账号 111/);
 assert.match(automatic,/手动设置/);
 assert.doesNotMatch(automatic,/<input/);
 const manual=renderToStaticMarkup(<FarmLimit {...limit} value="100"/>);
 assert.match(manual,/value="100"/);
 assert.match(manual,/恢复自动/);
 assert.doesNotMatch(manual,/role="alert"/);
 assert.match(renderToStaticMarkup(<FarmLimit {...limit} value=""/>),/role="alert"/);
});

test('Automatic preflight omits unresolved limits and keeps mandatory item approvals explicit',()=>{
 const farm={questId:94145437,phase:1,count:3,maxTrials:24,offline:true};
 const preview=(markup:string)=>{
   const json=markup.match(/<textarea[^>]*>([^<]*)<\/textarea>/)?.[1];
   assert.ok(json);
   return JSON.parse(json.replaceAll('&quot;','"'));
 };
 const weekly=renderToStaticMarkup(<FarmAutomation disabled={false}/>);
 assert.match(weekly,/自有从者.*羁绊加成礼装/);
 assert.deepEqual(preview(weekly),{kind:'weekly',options:{count:1,weeklyStrategy:'native',rotation:'reserve'}});
 const noPods={ap:40,stormPods:0};
 const free=renderToStaticMarkup(<FarmAutomation disabled={false} farm={farm} grand={noPods}/>);
 assert.match(free,/40 AP × 3 场 = 120 AP/);
 assert.deepEqual(preview(free),{kind:'farm_rotate',options:{...farm,rotation:'reserve'}});
 const fixed=renderToStaticMarkup(<FarmAutomation disabled={false} cost={90} farm={farm} grand={noPods}/>);
 assert.equal(preview(fixed).options.costLimit,90);
 const invalid=renderToStaticMarkup(<FarmAutomation disabled={false} cost={NaN} farm={farm} grand={noPods}/>);
 assert.doesNotMatch(invalid,/<textarea/);
 const needsPods=renderToStaticMarkup(<FarmAutomation disabled={false} farm={farm} grand={{ap:40,stormPods:1}}/>);
 assert.match(needsPods,/填写足够的上限/);
 assert.doesNotMatch(needsPods,/<textarea/);
});

test('Grand replay shows the registered slot, resolved effect, board counts and three CE slots',()=>{
 const names={servants:new Map([[100100,'剑士']]),equips:new Map([[1,'普通礼装 A']])};
 const grand={verified:true,slot:2,svtId:100100,bondMode:'np50',switchRequired:true,baseSquares:46,grandSquares:9,
  equip1:{id:1,lv:100,limitBreak:true},equip2:{id:2,lv:80,limitBreak:false}} as const;
 const verified=renderToStaticMarkup(<FarmGrandResult grand={grand} {...names} turns={[{turn:1,actions:[
  {kind:'skill',actor:3,skill:1,target:2},{kind:'swap',out:3,in:4},{kind:'master',skill:1,target:null},
  {kind:'skill',actor:4,skill:2,target:2},{kind:'np',actor:2}]}]}/>);
 for(const text of ['本人冠位','2 号位','剑士','初始 NP 50%','职阶刻痕 46 格','冠位刻痕 9 格','普通礼装 A',
  'Lv.100 · 满破','羁绊礼装','#2','Lv.80 · 未满破','报酬礼装','未装备'])assert.ok(verified.includes(text),text);
 assert.match(verified,/请在游戏内核对/);
 assert.match(verified,/第 1 回合（按初始站位）/);
 assert.match(verified,/3 号位技能 1 给 2 号位 → 换人 3 ↔ 4 → 御主技能 1 → 4 号位技能 2 给 2 号位 → 2 号位宝具/);
 assert.doesNotMatch(verified,/未验证|已切换/);
 const preset=renderToStaticMarkup(<FarmGrandResult grand={{...grand,switchRequired:false}} {...names}/>);
 assert.doesNotMatch(preset,/请在游戏内核对/);
 const fallback=renderToStaticMarkup(<FarmGrandResult grand={{verified:false}} {...names}
  turns={[{turn:1,actions:[{kind:'np',actor:2}]}]}/>);
 assert.match(fallback,/未验证伤害/);
 assert.doesNotMatch(fallback,/初始 NP|剑士|宝具/);
});

test('class-board effect remains independent of a named bond CE and preserves unspecified imports',()=>{
 for(const [value,expected] of [[true,'np50'],[false,'original'],[undefined,'any']] as const){
  const member:Json={grandSvt:true,classBoardData:{grandBondEquipSkillChange:value,future:1}};
  const before=structuredClone(member);
  assert.equal(grandBondEffect(member),expected);assert.deepEqual(member,before);
 }
 assert.equal(grandBondEffect({grandSvt:true,equip2:{id:9310000}}),'any');
 assert.equal(grandBondEffectLabel({classBoardData:{grandBondEquipSkillChange:true}}),'NP 50% 替换效果');
});

test('effect edits preserve original bond CE, unrelated class-board fields, and explicit false',()=>{
 const member:Json={svtId:100100,grandSvt:true,equip1:{id:10},equip2:{id:20,future:['legacy']},equip3:{id:30},classBoardData:{future:{keep:true}},unknown:null};
 const before=structuredClone(member);
 setGrandBondEffect(member,'np50');assert.equal(member.classBoardData.grandBondEquipSkillChange,true);
 setGrandBondEffect(member,'original');assert.equal(member.classBoardData.grandBondEquipSkillChange,false);
 assert.equal(grandBondEffect(member),'original');
 setGrandBondEffect(member,'any');assert.deepEqual(member,before);
});

test('new effect-only requirements need no equip2 ID and invalid edits do not mutate data',()=>{
 const member:Json={grandSvt:true};setGrandBondEffect(member,'any');assert.deepEqual(member,{grandSvt:true});
 setGrandBondEffect(member,'np50');assert.deepEqual(member,{grandSvt:true,classBoardData:{grandBondEquipSkillChange:true}});
 for(const value of [{grandSvt:false},{grandSvt:true,classBoardData:'invalid'}]){
  const before=structuredClone(value);assert.throws(()=>setGrandBondEffect(value,'np50'));assert.deepEqual(value,before);
 }
});
