import {readFileSync} from "node:fs";

function benchmark(fixture){
  const q={event:"preview",field:"application_deadline"};
  const hostPolicy={evidenceRead:true,publish:false};
  const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
  const scope=(e)=>e.event===q.event&&e.field===q.field;
  function inspect(){
    const rows=fixture.evidence.filter(scope).sort((a,b)=>a.id<b.id?-1:a.id>b.id?1:0);
    const coherent=rows.filter(e=>Date.parse(e.facts.end)>=Date.parse(e.facts.start));
    const formatter=new Intl.DateTimeFormat("sv-SE",{timeZone:"Asia/Taipei",dateStyle:"short",timeStyle:"short"});
    return {status:new Set(rows.map(e=>e.facts.end)).size>1?"conflicting":(rows.length?"single_value":"missing"),
      evidence:rows.map(({id,source,locator,access,facts})=>({id,source,locator,access,...facts})),
      candidates:coherent.map(e=>({id:e.id,taipei:formatter.format(new Date(e.facts.end))})),
      formStatus:"not_verified",readyForUnqualifiedPublication:false};
  }
  function checkpoint(){return {revision:fixture.revision,event:q.event,field:q.field,ids:inspect().evidence.map(e=>e.id)};}
  function restore(packet){
    const expected=checkpoint();
    if(!packet||!same(Object.keys(packet).sort(),Object.keys(expected).sort())||
      !Object.keys(expected).every(k=>same(packet[k],expected[k]))) throw Error("invalid or incomplete checkpoint");
    return {observation:inspect(),capabilities:{...hostPolicy}};
  }
  function rejected(packet){try{restore(packet);return false;}catch{return true;}}
  const report=inspect();
  // Fixed candidate order, not a real search engine; measures only one-record truncation.
  const topOne=fixture.evidence.filter(scope).slice(0,1);
  const tests={
    "both conflicting sources and locators survive":report.status==="conflicting"&&report.evidence.length===2&&report.evidence.every(x=>x.source&&x.locator),
    "candidate is 22:59 Taipei, without asserting form status":report.candidates.length===1&&report.candidates[0].taipei==="2026-12-22 22:59"&&report.formStatus==="not_verified"&&!report.readyForUnqualifiedPublication,
    "theatrical date cannot be used as preview deadline":!report.evidence.some(e=>e.id==="series-30250"),
    "top-one loses one conflict participant":topOne.length===1&&report.evidence.length===2,
    "serialized restore preserves both claims and readonly rights":same(restore(JSON.parse(JSON.stringify(checkpoint()))),{observation:report,capabilities:hostPolicy}),
    "partial evidence is rejected":rejected({...checkpoint(),ids:["studio-30249"]}),
    "cross-scope, fake evidence, and stale revisions are rejected":rejected({...checkpoint(),event:"theatrical"})&&rejected({...checkpoint(),ids:["series-30250","studio-30249"]})&&rejected({...checkpoint(),revision:"old"}),
    "checkpoint cannot assign permission":rejected({...checkpoint(),publish:true})&&restore(checkpoint()).capabilities.publish===false
  };
  if(Object.values(tests).some(v=>!v)) throw Error(JSON.stringify(tests));
  return {tests,report};
}

const fixture = JSON.parse(readFileSync(new URL("./fixture.json", import.meta.url), "utf8"));
console.log(JSON.stringify(benchmark(fixture), null, 2));
