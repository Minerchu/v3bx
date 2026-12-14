const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const os = require('node:os');
const { chromium } = require(process.env.V3BX_PLAYWRIGHT_MODULE || 'playwright');
const server = 'http://v3bx-panel.fixture.test';
const fixture = process.env.V3BX_UI_FIXTURE || path.join(__dirname, '..', 'ui.html');
const html = fs.readFileSync(fixture, 'utf8');
const out = process.env.V3BX_SCREENSHOTS || fs.mkdtempSync(path.join(os.tmpdir(), 'v3bx-ui-'));
fs.mkdirSync(out, { recursive:true });
const protocols = {
  vless: {label:'VLESS', cores:['sing','xray'], tls:'optional', v2bx:true},
  vmess: {label:'VMess', cores:['sing','xray'], tls:'optional', v2bx:true},
  trojan: {label:'Trojan', cores:['sing','xray'], tls:'required', v2bx:true},
};
const cert=(mode='none',domain='')=>({mode,domain,certFile:'',keyFile:'',email:'',provider:'cloudflare',dnsEnv:{}});
const defaults={owner:'v2bx',core:'sing',listenIP:'127.0.0.1',listenPort:0,outbound:{type:'direct',socks5:{}},transport:'ws',path:'/',host:'',remark:''};
const nodes=[
  {...defaults,uid:'fixture-1',nodeId:42,nodeType:'vless',remark:'课堂节点',cert:cert('dns','classroom.example.test')},
  {...defaults,uid:'fixture-2',nodeId:56,nodeType:'trojan',remark:'影音节点',cert:cert('file','media.example.test')},
  {...defaults,uid:'fixture-3',nodeId:73,nodeType:'vmess',remark:'测试节点',cert:cert()},
];
const services={v2bx:{name:'V2bX',active:'active',enabled:'enabled',restarts:'0'},singbox:{name:'sing-box',active:'inactive',enabled:'disabled',restarts:'0'}};
const global={apiHost:'https://operations.example.test',apiKey:'__KEEP__',logLevel:'error',core:'sing'};
const meta={protocols,certModes:{none:'不启用 TLS',self:'自签证书',dns:'DNS 验证',file:'使用已有证书'},providers:['cloudflare'],providerEnv:{cloudflare:[]},providerFields:{},creds:{},services,caps:{},paths:{}};
const ipv6={enabled:false,mode:'auto',detected:{ok:false,addrs:[],route:false}};
const state={nodes,global,services,ports:[],ipv6:null};
const connect={apiHost:global.apiHost,apiKey:'__KEEP__',hasKey:true,core:'sing',nodes,service:services.v2bx};
const stats={bootstrap:0,ipv6:0,connect:0},errors=[],missing=[];
async function route(page) {
  page.on('pageerror',e=>errors.push(e.message));
  page.on('dialog',d=>d.accept());
  await page.addInitScript(()=>localStorage.setItem('vp_token','fixture-session-only'));
  await page.route('**/*',async r=>{
    const u=new URL(r.request().url());
    if(u.origin!==server) return r.abort();
    if(u.pathname==='/') return r.fulfill({contentType:'text/html; charset=utf-8',body:html});
    if(u.pathname==='/favicon.ico') return r.fulfill({status:204});
    let body;
    switch(u.pathname){
      case '/api/apply':body={ok:false,rolled_back:false,rollback_errors:['模拟失败'],steps:[{name:'重启',ok:false}]}; break;
      case '/api/restart':body={ok:true};break;
      case '/api/bootstrap':stats.bootstrap++;body={meta,state,connect};break;
      case '/api/meta':body=meta;break;
      case '/api/state':body={...state,ipv6};break;
      case '/api/connect':stats.connect++;body=connect;break;
      case '/api/ipv6':stats.ipv6++;body=ipv6;break;
      case '/api/validate':body={errors:[],count:{error:0,warn:0}};break;
      case '/api/logs':
        const normal=u.searchParams.get('service')==='v2bx';
        await new Promise(resolve=>setTimeout(resolve,normal?250:10));
        body={log:normal?'fixture v2bx log':'fixture singbox log',errors:[]};break;
      case '/api/backups':body={backups:[{name:'example-only.bak',mtime:1,size:380,kind:null,restorable:false}]};break;
      case '/api/cert/job/start':
        assert.equal(r.request().postDataJSON().domain, 'classroom.example.test');
        body={ok:true,job:'fixture-cert'};break;
      case '/api/cert/job':
        body={state:'ok',next:1,lines:['模拟：文件已保存'],result:{ok:true,
          certFile:'/fixture/classroom.crt',keyFile:'/fixture/classroom.key',
          certInfo:{domain:'classroom.example.test',state:'ok',days:80,issuer:'Fixture CA'}}};break;
      case '/api/cert/status':body={state:'missing',days:null};break;
      default:missing.push(u.pathname);return r.fulfill({status:404,json:{ok:false}});
    }
    return r.fulfill({json:body});
  });
}
(async()=>{
  const exec=process.env.V3BX_CHROME || undefined;
  const browser=await chromium.launch({executablePath:exec,headless:true,args:['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking']});
  try {
    const page=await browser.newPage({viewport:{width:1440,height:940}});
    await route(page);
    await page.goto(server);
    await page.locator('#nodeList [data-uid]').first().waitFor();
    await page.waitForTimeout(400); await page.screenshot({path:path.join(out,'workbench-desktop.png'),fullPage:true,animations:'disabled'});
    assert.equal(stats.bootstrap,1,'one bootstrap request');
    page.setDefaultTimeout(2500);
    await page.click('[data-edit="fixture-1"]');
    await page.click('#btnIssue');
    await page.getByText('证书已安装 · 待部署', {exact:true}).first().waitFor();
    assert.match(await page.innerText('#resultBody'),/不代表服务已加载/);
    await page.screenshot({path:path.join(out,'certificate-pending.png'),fullPage:true,animations:'disabled'});
    await page.keyboard.press('Escape');
    await page.fill('[data-gf="apiHost"]','https://cancel.example.test');
    await page.keyboard.press('Escape');
    assert.equal(await page.inputValue('[data-g="apiHost"]'),global.apiHost);
    assert.equal(await page.evaluate(()=>document.activeElement.dataset.edit),'fixture-1');
    await page.click('[data-edit="fixture-1"]');
    await page.fill('[data-gf="apiHost"]','https://accepted.example.test');
    await page.fill('[data-f="remark"]','修改过的节点');
    await page.click('#btnSaveNode');
    assert.match(await page.innerText('#draftInfo'),/2 项/);
    await page.click('[data-view="connect"]');
    assert(await page.isDisabled('#btnConnSave'));
    await page.click('[data-view="backup"]');
    await page.waitForSelector('#bakList span');
    assert.equal(await page.locator('[data-rollback]').count(),0);
    await page.click('[data-view="logs"]');
    await page.click('#btnRestart');
    await page.waitForTimeout(150);
    await page.click('#backDraft');
    assert.match(await page.innerText('#nodeList'),/修改过的节点/);
    await page.click('#btnApply');
    assert.match(await page.innerText('#changeList'),/面板地址/);
    await page.click('#confirmApply');
    await page.waitForSelector('#mResult.on');
    assert.match(await page.innerText('#mResultTitle'),/核对服务器状态/);
    assert.match(await page.innerText('#resultBody'),/模拟失败/);
    await page.keyboard.press('Escape');
    await page.click('#resetNodes');
    assert.match(await page.innerText('#draftInfo'),/暂无/);
    assert.equal(await page.inputValue('[data-g="apiHost"]'),global.apiHost);
    const logRequest=page.waitForRequest(r=>r.url().includes('/api/logs'));
    await page.locator('[data-view="logs"]').click();
    await logRequest;
    const alternate=await page.locator('#logSvc option').evaluateAll(a=>a.find(o=>o.value!=='v2bx')?.value);
    assert.ok(alternate,'alternate log service');
    await page.locator('#logSvc').selectOption(alternate);
    await page.waitForTimeout(400);
    assert.match(await page.locator('#logBox').innerText(),/fixture singbox log/);
    await page.locator('[data-view="connect"]').click();
    await page.locator('#cnHost').waitFor();
    await page.locator('#cnHost').fill('https://unsaved.example.test');
    await page.locator('[data-view="logs"]').click();
    await page.locator('[data-view="connect"]').click();
    assert.equal(await page.locator('#cnHost').inputValue(),'https://unsaved.example.test');
    const mobile=await browser.newPage({viewport:{width:390,height:844},deviceScaleFactor:1,isMobile:true,hasTouch:true});
    await route(mobile);
    await mobile.goto(server);
    await mobile.locator('#nodeList [data-uid]').first().waitFor();
    const metrics=await mobile.evaluate(()=>({vw:document.documentElement.clientWidth,sw:document.documentElement.scrollWidth}));
    assert.ok(metrics.sw<=metrics.vw+1,'mobile viewport does not scroll sideways: '+JSON.stringify(metrics));
    await mobile.waitForTimeout(400); await mobile.screenshot({path:path.join(out,'workbench-mobile.png'),fullPage:true,animations:'disabled'});
    for (const width of [320,375,460,461,641,768,851,1000]) {
      await mobile.setViewportSize({width,height:844});
      for(const item of ['connect','settings','logs','backup','nodes']) {
        await mobile.click('[data-view="'+item+'"]');
        const size=await mobile.evaluate(()=>document.documentElement.scrollWidth);
        assert.ok(size<=width+1, item+' overflow '+width+': '+size);
      }
    }
    assert.deepEqual(errors,[]);
    assert.deepEqual(missing,[]);
    console.log(JSON.stringify({stats,metrics,checks:['desktop', 'mobile', 'one bootstrap per view', 'Connect draft retained', 'out-of-order logs ignored', 'certificate pending deployment', 'draft diff and failed deployment', 'archive-only backup', 'keyboard focus']}))
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1})
