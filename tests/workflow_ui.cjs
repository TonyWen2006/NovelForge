// Execute Studio handlers against an isolated HTTP server. No real browser required.
const vm = require("node:vm");
const assert = require("node:assert/strict");
(async () => {
  const base = process.argv[2];
  const html = await (await fetch(base)).text();
  const elements = new Map();
  for (const [,id] of html.matchAll(/\bid="([^"]+)"/g)) {
    assert.ok(!elements.has(id),id);
    elements.set(id,{value:"",textContent:"",style:{},selectedOptions:[],
      classList:{add(){},remove(){}},addEventListener(){},
      replaceChildren(...options){this.value=options[0]?.value??"";}});
  }
  const el = id => {assert.ok(elements.has(id),id);return elements.get(id);};
  const ctx = vm.createContext({document:{getElementById:el,querySelectorAll:()=>[]},
    window:{addEventListener(){}}, Option:class{constructor(label,v){this.value=v;}},
    fetch:(url,o)=>fetch(base+url,o),confirm:()=>true,setTimeout:()=>{}});
  await vm.runInContext(html.split("<script>")[1].split("</script>")[0],ctx);
  const run = op=>vm.runInContext("work("+JSON.stringify(op)+")",ctx);
  const fill = data=>Object.entries(data).forEach(([id,v])=>el(id).value=v);
  fill({bookName:"临时演练",bookGenre:"悬疑",bookHero:"徐初",bookTrait:"开锁匠",bookEra:"modern"});
  await run("create");
  assert.ok(el("projectSelect").value.startsWith("book-"),el("toast").textContent);
  for(let i=1;i<=2;i++){
    fill({outlineTitle:"第"+i+"次问价",outlineGoal:"找人",outlineScenes:"敲门\n验锁",
      outlineOrder:"里面开了 -> 敲了",outlineMin:6,outlineMax:100,outlineHookType:"question",outlineHook:"谁开的门？"});
    await run("outline");
    assert.match(el("toast").textContent,/计划已保存/);
  }
  await run("voices");
  assert.equal(el("workVoices").hidden,false);
  assert.match(el("workVoiceText").textContent,/尚无可归属/);
  await run("write");
  assert.match(el("workTask").textContent,/开锁匠/);
  fill({workDraft:"第一章 验锁\n徐初敲了三下门。门从里面开了。"});
  vm.runInContext("updateDraftStats()",ctx);
  assert.match(el("workStats").textContent,/正文 13 汉字.*字数达标/);
  await run("save");
  fill({workNotes:"核对门锁"});
  await run("repair");
  assert.match(el("workTask").textContent,/核对门锁/);
  await run("review");
  assert.match(el("workChecks").textContent,/顺序待核/);
  assert.equal(el("workChecks").hidden,false);
  const review = JSON.parse(el("workTask").textContent.match(/\x60{3}json\n(.*?)\n\x60{3}/s)[1]);
  fill({workDraft:"徐初推了一下门。"});
  await run("diff");
  assert.match(el("workStatus").textContent,/请先保存/);
  fill({workDraft:"第一章 验锁\n徐初敲了三下门。门从里面开了。"});
  review.approved=true;
  review.unchanged_reason="没有变化";
  fill({workReply:JSON.stringify(review)});
  await run("preview");
  assert.equal(el("workPreview").hidden,false,el("workStatus").textContent);
  await run("settle");
  assert.equal(Number(el("workChapter").value),2,el("workStatus").textContent);
  assert.match(el("workTask").textContent,/第2章/);
  assert.equal(el("workDraft").value,"");
  assert.equal(el("workVoices").hidden,true);
  assert.equal(el("workVoiceText").textContent,"");
  assert.equal(el("workKeep").value,"");
  fill({workDraft:"门从里面开了。徐初才敲了三下门。"});
  await run("save");
  fill({workDraft:"徐初敲了两下门。门从里面开了。不可名状。",workKeep:"三下门"});
  await run("save");
  await run("diff");
  assert.equal(el("workQuality").hidden,false,el("workStatus").textContent);
  assert.match(el("workDirection").textContent,/版本 1 → 版本 2/);
  assert.match(el("workVerify").textContent,/三下门/);
  assert.match(el("workAdded").textContent,/不可名状/);
  assert.match(el("workAdded").textContent,/顺序待核/);
  vm.runInContext("clearComparison()",ctx);
  assert.equal(el("workQuality").hidden,true);
  console.log("Studio handlers OK");
})().catch(e=>{console.error(e); process.exitCode=1;});
