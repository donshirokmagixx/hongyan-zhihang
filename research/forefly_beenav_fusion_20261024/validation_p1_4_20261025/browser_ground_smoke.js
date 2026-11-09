async (page) => {
  const posts=[], errors=[];
  const onRequest=req=>{if(req.method()==='POST') posts.push({url:new URL(req.url()).pathname,body:req.postDataJSON()});};
  const onError=error=>errors.push(String(error));
  const assert=(condition,message)=>{if(!condition) throw new Error(message);};
  page.on('request',onRequest); page.on('pageerror',onError);
  try {
    await page.setViewportSize({width:1440,height:1000});
    await page.getByLabel('任务指令',{exact:true}).fill('检查施工路口，不要降落');
    await page.getByLabel('解析方式',{exact:true}).selectOption('offline');
    await page.getByLabel('运行配置',{exact:true}).selectOption('city_local_geometry_shadow_v1');
    await page.getByText('采集预算',{exact:true}).click();
    await page.getByLabel('RGBD 请求上限',{exact:true}).fill('3');
    const creating=page.waitForResponse(r=>r.request().method()==='POST' && new URL(r.url()).pathname==='/api/runtime/missions');
    await page.getByRole('button',{name:'生成并保存任务',exact:true}).click();
    const created=await (await creating).json(); const mid=created.id;
    assert(created.contract.runConfiguration.regionSnapshot.review.state==='pending','region cannot be reviewed');
    const pathPanel=page.locator('#research-path-check');
    await pathPanel.locator(':scope > summary').click();
    const requestPath=async()=> {
      const response=page.waitForResponse(r=>r.request().method()==='POST' && r.url().endsWith('/missions/'+mid+'/check-path'));
      await page.getByRole('button',{name:'核验整段路径',exact:true}).click();
      const res=await response; assert(res.status()===200,'path HTTP error '+res.status()); return await res.json();
    };
    const draft=await requestPath();
    assert(draft.geometryState==='unknown' && draft.runId===null,'draft candidate must remain unknown');
    const starting=page.waitForResponse(r=>r.request().method()==='POST' && r.url().endsWith('/missions/'+mid+'/start'));
    await page.getByRole('button',{name:'开始只读采集',exact:true}).click();
    const started=await (await starting).json();
    await page.waitForFunction(async id=>{
      const r=await fetch('/api/runtime/missions/'+id); const m=await r.json();
      return m.state==='unconfirmed' && m.captureSession?.exitConfirmed===true && m.usageRecovery?.state==='reconciled';
    },mid,{timeout:35000,polling:300});
    await page.getByText('低空区域与路径预检查（只读）',{exact:true}).waitFor();
    await pathPanel.locator(':scope > summary').click();
    const hypothetical=await requestPath();
    await page.getByRole('heading',{name:'通行空间未核实 · 未执行运动',exact:true}).waitFor();
    await page.getByLabel('路径起点来源',{exact:true}).selectOption('recorded_body');
    await page.getByLabel('路径点（每行 x, y, z，单位米）',{exact:true}).fill('0, 0, -1.5');
    const recorded=await requestPath();
    assert(recorded.geometryState==='blocked' && recorded.startSource==='recorded_body','ground body must be blocked');
    assert(recorded.controlApplied===false && recorded.waypoints[0].z>1,'must use ground body, no motion');
    await page.getByRole('heading',{name:'路径被阻挡 · 未执行运动',exact:true}).waitFor();
    const {report,events}=await page.evaluate(async id=>({
      report:await (await fetch('/api/runtime/missions/'+id+'/report')).json(),
      events:(await (await fetch('/api/runtime/missions/'+id+'/events')).json()).events
    }),mid);
    const m=report.mission;
    assert(m.usage.sensorFrameRequests===3 && m.usage.pathCheckRequests===3,'resource costs');
    assert(m.captureSession.processStarts===1 && m.captureSession.exitConfirmed,'single exited worker');
    assert(m.result.mission_success==='unknown' && m.usage.llmRequests===0,'no completion or LLM');
    await page.getByRole('link',{name:'查看同次运行事实报告',exact:true}).click();
    await page.getByText('成本、版本与原始记录',{exact:true}).click();
    await page.getByRole('heading',{name:'路径被阻挡 · 未执行运动',exact:true}).waitFor();
    const hypEvent=events.find(e=>e.eventType==='path_check_completed' && e.payload.pathCheckId===hypothetical.pathCheckId);
    const first=events[0];
    const eventButton=seq=>page.locator('.runtime-timeline button').filter({has:page.locator('.runtime-timeline__sequence',{hasText:new RegExp('^#'+seq+'$')})});
    await eventButton(hypEvent.seq).click();
    await page.getByRole('heading',{name:'通行空间未核实 · 未执行运动',exact:true}).waitFor();
    assert(await page.getByRole('heading',{name:'路径被阻挡 · 未执行运动',exact:true}).count()===0,'future path hidden');
    await eventButton(first.seq).click();
    await page.getByText('当前事件范围内尚无同次运行的路径核验。',{exact:true}).waitFor();
    await page.getByRole('button',{name:'回到最新记录',exact:true}).click();
    await page.getByRole('heading',{name:'路径被阻挡 · 未执行运动',exact:true}).waitFor();
    await page.getByRole('link',{name:'返回同次运行总控',exact:true}).click();
    assert(new URL(page.url()).searchParams.get('missionId')===mid,'control identity');
    assert(new URL(page.url()).searchParams.get('runId')===started.runId,'run identity');
    await page.goto('http://127.0.0.1:5174/research'+new URL(page.url()).search);
    await page.getByText('低空区域与路径预检查（只读）',{exact:true}).click();
    await page.setViewportSize({width:390,height:844});
    const viewport=await page.evaluate(()=>({width:innerWidth,scrollWidth:document.documentElement.scrollWidth}));
    assert(viewport.scrollWidth<=viewport.width,'mobile overflow');
    await page.screenshot({path:'E:/AUTMS/research/forefly_beenav_fusion_20261024/validation_p1_4_20261025/path_check_mobile.png',fullPage:true});
    await page.setViewportSize({width:1440,height:1000});
    assert(errors.length===0,'browser errors '+errors.join(';'));
    assert(posts.length===5 && posts.every(p=>p.url.startsWith('/api/runtime/missions')),'unexpected POSTs');
    return {passed:true,missionId:mid,runId:started.runId,draftPathId:draft.pathCheckId,hypotheticalPathId:hypothetical.pathCheckId,recordedPathId:recorded.pathCheckId,states:[draft.geometryState,hypothetical.geometryState,recorded.geometryState],bodyStart:recorded.waypoints[0],usage:m.usage,exitConfirmed:m.captureSession.exitConfirmed,threePageIdentity:true,eventPrefixIsolation:true,viewport,posts,errors};
  } finally { page.off('request',onRequest); page.off('pageerror',onError); }
}
