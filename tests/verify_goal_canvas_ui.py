"""Real HTTP + canvas; use an isolated Store and deterministic planning responses."""
from pathlib import Path
import os
import json
import re
import base64
import tempfile
from threading import Thread
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
from workbench.server import handler
from workbench import bot_hub, goals_plans, providers, secretary_prep
from workbench.store import Store, now, digest, claim, finish


real_turn = goals_plans.compute_goal_pm_chat_turn


def proposal(context):
    if context.get('media') or context.get('replay'):
        return real_turn(context)
    title = context['text']
    if context['action'] != 'draft_plan':
        return dict(operation='discuss', reply='已收到，**计划保持不变**。',
                    surfaces=[dict(component='veeco.callout',props={'title':'交接说明','body':'两路独立推进。'})])
    nodes = [
        ('site','web','核对官方网站',[]),('yt','video','筛选公开视频',[]),
        ('audio','video','收集多语证据',['yt']),('sitecheck','audit','核对商务入口',['site']),
        ('both','audit','归并两路结果',['audio','sitecheck']),('ok','human','本人核对交付',['both'])]
    groups = [('web','独立官网'),('video','视频频道'),('audit','核验与归并'),('human','本人验收')]
    return dict(operation='replace_plan', title='多来源核验试点', reply='已拆为四个事项，确认前仅保存方案。\n1. **目标画像**：核实依据。\n2. **独立寻源**：按需核验。',
                phases=[dict(id=k,title=t) for k,t in groups], criteria=['核对来源和证明材料'],
                milestones=[dict(id=k,phase_id=i,title=t,body='仅核实已提供的样例，不外发',flow='brief',
                                 owner_type='me' if i=='human' else 'agent',deps=d) for k,i,t,d in nodes])


def verify():
    out = Path(os.environ.get('APLIOT_UI_SCREENSHOTS', tempfile.gettempdir()))
    out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {
        'APLIOT_AGENT_MODE':'local','APLIOT_DISABLE_LARK_PROBE':'1','APLIOT_DISABLE_REMOTE_ACCESS':'1',
        'APLIOT_DISABLE_UPDATE_CHECK':'1','APLIOT_BROWSER_POOL_DIR':str(Path(root)/'profiles')
    }),patch.object(goals_plans,'compute_goal_pm_chat_turn',side_effect=proposal) as pm:
        store=Store(root)
        with store.tx() as db:
            providers.update_onboarding_state(db, store.root, {'completed':True,'line':'personal'},local_desktop=True)
            bot_hub.ensure_bot_thread(db,store_root=store.root)
            db.execute("INSERT INTO lines(id,name,share,learn) VALUES('entry_proj','Demo Project',0,0)")
            db.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',('pair:'+digest('ui-goal'),now()+900))
        with ThreadingHTTPServer(('127.0.0.1',0), handler(store,local_desktop=True)) as srv,sync_playwright() as pw:
            Thread(target=srv.serve_forever,daemon=True).start()
            endpoint=os.getenv('VEECO_TEST_CDP_URL')
            browser=pw.chromium.connect_over_cdp(endpoint) if endpoint else pw.chromium.launch(headless=True)
            ctx=browser.new_context(viewport={'width':1440,'height':900})
            p=ctx.new_page()
            errors=[]
            p.on('pageerror',lambda x: errors.append(str(x)))
            p.on('console',lambda x: errors.append(x.text[:250]) if x.type=='error' else None)
            p.set_default_timeout(7000)
            def click(name):
                p.locator('[data-cmd="'+name+'"]:visible').first.click()
            def act(name,key=''):
                extra='[data-key="'+key+'"]' if key else ''
                if name=='edit':
                    p.locator(f'.gc-frame[data-task="{key}"] .gc-card').hover()
                p.locator('[data-cmd="botgoalcanvas"][data-act="'+name+'"]'+extra+':visible').first.click()
            def shot(name):
                p.wait_for_timeout(300)
                p.screenshot(path=str(out/(name+'.png')))
            try:
                url='http://127.0.0.1:'+str(srv.server_port)
                p.goto(url+'/#pair=ui-goal')
                p.wait_for_function('() => Boolean(data?.tasks)')
                p.evaluate("() => {applyTheme('light');command('page','bot')}")
                p.locator('[data-cmd=botrailmode][data-key=goals]').first.click()
                click('botgoalcanvascreate')
                expect(p.locator('#agentForm[data-goal-start]')).to_be_visible()
                expect(p.locator('#agentInput')).to_have_count(1)
                expect(p.locator('#bgtCreateIntentInput,[data-blank]')).to_have_count(0)
                p.evaluate("() => applyTheme('dark')")
                shot('chat-create-dark')
                p.fill('#agentInput','项目 A 的私有草稿')
                p.locator('[data-picker-trigger=bgtCreateLinePicker]').click()
                p.locator('#apPopover [data-value=entry_proj]').first.click()
                expect(p.locator('#agentInput')).to_have_value('')
                assert p.evaluate('()=>_botComposerUploadLine()')=='entry_proj'
                p.fill('#agentInput','项目 B 的目标')
                p.reload()
                expect(p.locator('#agentForm[data-goal-start]')).to_be_visible()
                expect(p.locator('#agentInput')).to_have_value('项目 B 的目标')
                assert p.evaluate('()=>_botComposerUploadLine()')=='entry_proj'
                p.set_viewport_size({'width':390,'height':844})
                p.evaluate("() => applyTheme('light')")
                shot('chat-create-mobile')
                assert p.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
                p.set_viewport_size({'width':1440,'height':900})
                p.locator('[data-picker-trigger=bgtCreateLinePicker]').click()
                p.locator('#apPopover [data-value=personal]').first.click()
                expect(p.locator('#agentInput')).to_have_value('项目 A 的私有草稿')
                with store.read() as db:
                    assert db.execute("SELECT count(*) FROM goals").fetchone()[0]==0
                p.fill('#agentInput','先和我讨论多路核验计划，不要外发。')
                shot('create')
                p.locator('#agentInput').press('Enter')
                expect(p.locator('.gchat-stage').first).to_be_visible()
                assert pm.call_args.args[0]['text']=='先和我讨论多路核验计划，不要外发。'
                expect(p.locator('.bgt-v4-user-msg').last).to_contain_text('先和我讨论多路核验计划，不要外发。')
                p.locator('.gchat-map [data-j=canvas]:visible').first.click()
                expect(p.locator('.gc-card')).to_have_count(6)
                expect(p.locator('path.gc-hit')).to_have_count(5)
                with store.read() as db:
                    gid=db.execute('SELECT goal FROM goal_specs WHERE canvas=1').fetchone()[0]
                    assert db.execute('SELECT COUNT(*) FROM tasks WHERE id IN (SELECT id FROM candidates WHERE goal=?)',(gid,)).fetchone()[0]==0
                expect(p.locator('#botTaskPanel')).to_have_class(re.compile('.*is-collapsed.*'))
                expect(p.locator('.gc-shell #agentInput')).to_be_visible()
                expect(p.locator('#botTaskPanel #agentInput')).to_have_count(0)
                shot('plan')
                assert p.locator('.gc-world').evaluate('''el=>{
                    const cols=[...el.querySelectorAll('.gc-stage')];
                    const boxes=cols.map(c=>c.getBoundingClientRect());
                    return cols.map(c=>c.dataset.stage).join(',')==='web,video,audit,human' &&
                      boxes.every((b,i)=>Math.abs(b.top-boxes[0].top)<1 && (!i||b.left>boxes[i-1].right)) &&
                      cols.every((c,i)=>{
                        const rows=[...el.querySelectorAll('.gc-frame')].filter(t=>t.dataset.phase===c.dataset.stage)
                          .map(t=>t.getBoundingClientRect());
                        return rows.every((r,j)=>r.left>=boxes[i].left && r.right<=boxes[i].right &&
                          r.top>=boxes[i].top && r.bottom<=boxes[i].bottom &&
                          (!j||r.left>rows[j-1].right));
                      });
                }''')
                # A through-lane skips the video stage. The two inputs meet in the middle.
                assert p.locator('.gc-world').evaluate("""el=>{
                    const box=id=>el.querySelector('[data-task="'+id+'"]').getBoundingClientRect();
                    const row=id=>box(id).top;
                    const same=(a,b)=>Math.abs(row(a)-row(b))<1;
                    return same('site','sitecheck') && same('yt','audio') && same('both','ok') &&
                      row('audio')<row('both') && row('both')<row('sitecheck') &&
                      [...el.querySelectorAll('path.gc-hit')].every(edge=>{
                        for(let i=1;i<100;i++){
                          const pt=edge.getPointAtLength(edge.getTotalLength()*i/100).matrixTransform(edge.getScreenCTM());
                          for(const node of el.querySelectorAll('.gc-frame')){
                            const b=node.getBoundingClientRect();
                            if(pt.x>b.left+1&&pt.x<b.right-1&&pt.y>b.top&&pt.y<b.bottom)return false;
                          }
                        }
                        return true;
                      });
                }""")
                # An out-of-order graph: fan-out, fan-in, reversed sibling order and a separate task.
                p.evaluate("""()=>{
                    const g=_bgtGetGoal(botGoalsState.activeGoalId);
                    window.savedGrid=g;
                    const nodes=[['start',[]],['a',['start']],['b',['start']],['b2',['b']],
                      ['a2',['a']],['join',['a2','b2']],['other',[]]].map(([id,deps])=>
                      ({...g.nodes[0],id,phase_id:'web',title:id,deps}));
                    _bgtStoreGoal({...g,phases:[g.phases[0]],nodes});render();
                }""")
                expect(p.locator('.gc-frame')).to_have_count(7)
                assert p.locator('.gc-world').evaluate("""el=>{
                    const rect=id=>el.querySelector('[data-task="'+id+'"]').getBoundingClientRect();
                    const inline=(a,b)=>rect(a).right<rect(b).left && Math.abs(rect(a).top-rect(b).top)<1;
                    return inline('a','a2') && inline('b','b2') && rect('b').top>rect('a').bottom &&
                      rect('other').top>rect('b').bottom && rect('start').right<rect('a').left &&
                      rect('join').left>rect('a2').right;
                }""")
                # Only the canvas presentation is grouped. Selecting a lane keeps real task IDs.
                p.evaluate('''()=>{
                    const g=window.savedGrid;
                    const nodes=['Alpha','Beta','Gamma'].flatMap(lane=>[
                      {...g.nodes[0],id:lane,title:lane+' · Collect',deps:[]},
                      {...g.nodes[0],id:lane+'2',title:lane+' · Check',deps:[lane]},
                    ]);
                    _bgtStoreGoal({...g,phases:[g.phases[0]],nodes});render();
                }''')
                expect(p.locator('.gc-summary-card')).to_have_count(2)
                expect(p.locator('path.gc-edge')).to_have_count(1)
                expect(p.locator('.gc-hit,.gc-port')).to_have_count(0)
                act('bundle','Alpha')
                expect(p.locator('.gc-member')).to_have_count(3)
                act('task','Beta')
                expect(p.locator('.gc-lane.active')).to_have_text('Beta')
                expect(p.locator('.gc-row')).to_have_count(2)
                expect(p.locator('.gc-summary-card[data-key="Beta2"]')).to_be_visible()
                act('lane','Gamma')
                assert all('Gamma' in title for title in p.locator('.gc-row strong').all_text_contents())
                act('mode','full')
                expect(p.locator('.gc-frame')).to_have_count(6)
                expect(p.locator('path.gc-hit')).to_have_count(3)
                act('mode','overview')
                expect(p.locator('.gc-summary-card')).to_have_count(2)
                p.evaluate('()=>{_bgtStoreGoal(window.savedGrid);render()}')
                def edges(selector):
                    return set(map(tuple,p.locator(selector).evaluate_all(
                        'els=>els.map(el=>[el.dataset.from,el.dataset.to])')))
                pairs={('site','sitecheck'),('yt','audio'),('audio','both'),('sitecheck','both'),('both','ok')}
                assert edges('path.gc-hit')==pairs
                before=p.locator('[data-stage=audit]').bounding_box()['x']
                act('collapse','video')
                expect(p.locator('.gc-card')).to_have_count(4)
                assert p.locator('[data-stage=audit]').bounding_box()['x'] < before
                assert edges('path.gc-hit')=={('site','sitecheck'),('sitecheck','both'),('both','ok')}
                act('more')
                act('tree')
                expect(p.locator('#bgtTreeBoard')).to_be_visible()
                expect(p.locator('[data-key=video].bgt-node-branch')).to_have_attribute('aria-expanded','false')
                p.locator('[data-key=video].bgt-node-branch').click()
                expect(p.locator('#bgtTreeSvg path[data-from]')).to_have_count(5)
                assert edges('#bgtTreeSvg path[data-from]')==pairs
                act('view')
                expect(p.locator('.gc-frame')).to_have_count(6)
                assert edges('path.gc-hit')==pairs
                p.evaluate("()=>window.initialPlan=_bgtGetGoal(botGoalsState.activeGoalId)")
                act('edit','site')
                p.fill('#gcEditTitle','核对官网来源和更新频率')
                p.fill('#gcEditBody','对照两个版本的更新日期。')
                expect(p.locator('#gcEditTitle')).to_have_value('核对官网来源和更新频率')
                expect(p.locator('#gcEditBody')).to_have_value('对照两个版本的更新日期。')
                shot('inline')
                act('saveEdit')
                expect(p.locator('[data-phase=web]')).to_contain_text('核对官网来源和更新频率')
                p.evaluate('()=>{_bgtStoreGoal(window.initialPlan);render()}')
                expect(p.locator('[data-task=site]')).to_contain_text('核对官网来源和更新频率')
                with store.read() as db:
                    assert goals_plans.get_goal_detail(db,gid)['nodes'][0]['body']=='对照两个版本的更新日期。'
                act('edit','audio')
                expect(p.locator('#gcEditTitle')).to_have_value('收集多语证据')
                act('cancelEdit')
                act('scope','video')
                expect(p.locator('.gc-row')).to_have_count(2)
                p.fill('#agentInput','这两个任务怎么分工？')
                p.locator('#agentInput').press('Enter')
                expect(p.locator('#bgtRpFeedView')).to_contain_text('已收到')
                expect(p.locator('#bgtRpFeedView .a2ui-callout')).to_contain_text('两路独立推进')
                assert pm.call_args.args[0]['focus']==['yt','audio']
                p.set_viewport_size({'width':390,'height':844})
                shot('mobile')
                expect(p.locator('#agentInput')).to_be_visible()
                p.set_viewport_size({'width':1440,'height':900})
                p.locator('.gchat-map [data-j=canvas]:visible').first.click()
                act('check');shot('start')
                act('finalize')
                expect(p.locator('.gc-row')).to_have_count(2)
                act('fold','wait')
                expect(p.locator('.gc-row')).to_have_count(6)
                with store.read() as db:
                    assert len(goals_plans.get_goal_detail(db,gid)['tasks'])==2
                act('scope','video');act('hold_phase')
                expect(p.locator('[data-act=resume_phase]')).to_be_visible()
                act('clear')
                p.evaluate("() => applyTheme('dark')")
                shot('running')
                act('scope','video');act('resume_phase')
                expect(p.locator('[data-act=hold_phase]')).to_be_visible()
                # The node preview stops at 240 characters. The same task has a longer delivery preview.
                report = (
                    '**分级核验已完成。** 核对了来源和联系方式，以下为三个场景的统计。每个样例仅计算一次，待补充项单独标注。\n\n'
                    '### 分级结果\n\n'
                    '| 场景 | A 双片确认 | B 单片确认 | C 暂缓 | 合计 |\n'
                    '| --- | ---: | ---: | ---: | ---: |\n'
                    '| 教育培训 | 11 | 3 | 6 | 20 |\n'
                    '| 短剧与影视制作 | 3 | 0 | 1 | 4 |\n'
                    '| 产品演示与推广 | 2 | 1 | 0 | 3 |\n'
                    '| **合计** | 16 | 4 | 7 | **27** |\n\n'
                    '- 已核对分类依据。\n- 仅作内部核验。'
                )
                with store.read() as db:
                    target=next(n['task_id'] for n in goals_plans.get_goal_detail(db,gid)['nodes'] if n['id']=='yt')
                assert report.index('**合计**') < 240 < report.index('**27**') and target
                for _ in range(16):
                    with store.tx() as db:
                        job=claim(db,{'codex','claude','antigravity','deepseek','local'})
                        if not job: break
                        finish(db, job, {'output':report if job['id']==target else '已核验测试样例','pass':True})
                with store.tx() as db:
                    secretary_prep.sync_matters_from_sources(db,store_root=store.root)
                p.evaluate("() => loadBotGoalDetail(botGoalsState.activeGoalId)")
                act('task','yt')
                detail = p.locator('.gc-detail')
                p.evaluate("() => { toast(''); applyBubbleSkin('codex'); }")
                shot('delivery-dark')
                p.locator('.gc-item.picked').screenshot(path=str(out/'report-panel.png'))
                expect(detail.locator('[data-cmd="botgoalnodeverify"]')).to_be_visible()
                expect(detail.locator('h4')).to_have_text('分级结果')
                expect(detail.locator('tbody tr')).to_have_count(4)
                expect(detail.locator('tbody tr:last-child td:last-child strong')).to_have_text('27')
                expect(detail.locator('li')).to_have_count(2)
                expect(detail).not_to_contain_text('**')
                assert detail.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
                # Read-only Markdown cannot introduce actionable HTML or protocol widgets.
                assert p.evaluate("""() => {
                    const template = document.createElement('template');
                    template.innerHTML = _bgtProse('**note** <button data-cmd="botgoalact">text</button> [VEECO_QUESTION]hidden[/VEECO_QUESTION]');
                    const body = template.content;
                    return body.querySelector('strong')?.textContent === 'note' &&
                        !body.querySelector('button,[data-cmd]') && !body.textContent.includes('hidden');
                }""")
                # Never fill a clipped total from a different task or a mismatched preview.
                assert p.evaluate('''report => {
                    const g = {tasks: [{id:'another',delivery_excerpt:report},
                                       {id:'same',delivery_excerpt:'Revised: ' + report}]};
                    const preview = _bgtDeliveryPreview(g,{task_id:'same',excerpt:Array.from(report).slice(0,240).join('')});
                    return !preview.includes('27</strong>') && !preview.includes('Revised:') && preview.includes('…');
                }''',report)
                p.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); }")
                shot('delivery-light')
                p.set_viewport_size({'width':390,'height':844})
                p.evaluate("()=>{botState.mobileRailOpen=true;render()}")
                expect(detail.locator('table')).to_be_visible()
                shot('delivery-mobile')
                assert detail.locator('.table-scroll').evaluate("el => el.scrollWidth <= el.clientWidth + 1")
                assert detail.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
                p.set_viewport_size({'width':1440,'height':900})
                p.evaluate("()=>{applyTheme('dark');botState.mobileRailOpen=false;render()}")
                act('clear')
                act('row','ok')
                click('botgoalnodedone')
                expect(p.locator('[data-act=finish]:visible')).to_be_visible()
                act('finish');shot('review')
                expect(p.locator('.gc-review tbody tr:last-child td:last-child strong')).to_have_text('27')
                act('complete')
                expect(p.locator('.gc-bar')).to_contain_text('已验收')
                with store.read() as db:
                    assert goals_plans.get_goal_detail(db,gid)['status']=='done'
                with store.tx() as db:
                    old=goals_plans.launch_goal(db,dict(mode='planning',line='personal',title='Outreach 演示',scope='org'))
                    old_data=dict(goal_id=old['id'],text='保留 **用户原文**')
                    old_turn=proposal(dict(text='旧计划',action='draft_plan'))
                    for i, stage in enumerate(old_turn['phases']):
                        stage['date_range'] = '2026-12-26 ~ 2027-01-05' if i==1 else '2026-12-16 ~ 2026-12-25'
                    old_turn['reply']='本轮共四个阶段。\n\n1. **目标画像与名单准备**：按公开证据整理需求。\n2. **渠道核验**：核实每个商务入口。\n3. **分批拟稿**：保留独立来源。\n4. **效果复盘**：等待真实回执。'
                    goals_plans.apply_goal_pm_chat_turn(db,old_data,old_turn)
                p.evaluate('(gid) => openBotGoalTree(gid)',old['id'])
                expect(p.locator('#bgtTreeBoard')).to_be_visible()
                act('overview')
                expect(p.locator('#bgtRpFeedView .a2ui-metric-grid')).to_be_visible()
                expect(p.locator('#bgtRpFeedView li strong')).to_have_count(4)
                expect(p.locator('#bgtRpFeedView .bgt-v4-user-msg').last).to_have_text('保留 **用户原文**')
                p.wait_for_timeout(2600)
                expect(p.locator('.bgt-range').nth(1)).to_have_text('12/26 – 01/05')
                assert p.locator('.bgt-range').evaluate_all('''els=>els.every(el=>{
                    const box=el.closest('.bgt-node-branch').getBoundingClientRect();
                    return el.getBoundingClientRect().right < box.right && el.scrollWidth<=el.clientWidth+1;
                })''')
                shot('old-goal')
                p.locator('#bgt-node-site').click()
                click('botgoaleditnodeopen')
                p.fill('#bgtAddNodeBodyInput','核对本轮客户画像、内容归属与公开商务入口，逐项记录证据。缺少依据的线索保留待核，不得进入触达队列。')
                expect(p.locator('.bgt-editor-section')).to_have_count(3)
                p.locator('[data-cmd=botgoalnodeowner][data-key=me]').click()
                expect(p.locator('#bgtAddNodeOwnerInput')).to_have_value('')
                p.fill('#bgtAddNodeOwnerInput','本人')
                p.locator('[data-cmd=botgoalnodeowner][data-key=agent]').click()
                expect(p.locator('#bgtAddNodeOwnerInput')).to_have_value('本地 Agent')
                p.locator('[data-cmd=botgoalnodeowner][data-key=me]').click()
                expect(p.locator('#bgtAddNodeOwnerInput')).to_have_value('本人')
                shot('editor-dark')
                p.locator('[data-cmd=botgoalnodedeptoggle]').first.click()
                expect(p.locator('.bgt-editor-count')).to_contain_text('1')
                p.evaluate("() => applyTheme('light')")
                shot('editor-light')
                p.set_viewport_size({'width':390,'height':844})
                shot('editor-mobile')
                assert p.locator('.bgt-editor').evaluate("el => el.scrollWidth<=el.clientWidth && el.getBoundingClientRect().bottom<=innerHeight")
                click('botgoaladdnodeclose')
                p.set_viewport_size({'width':1440,'height':900})
                act('view')
                expect(p.locator('.gc-card')).to_have_count(6)
                act('edit','site')
                expect(p.locator('#gcEditTitle')).to_have_value('核对官方网站')
                act('cancelEdit')
                def drag(start, end):
                    p.locator(start).locator('..').hover()
                    pc = p.locator(start).bounding_box()
                    p.mouse.move(pc["x"]+pc["width"]/2,pc["y"]+pc["height"]/2)
                    p.mouse.down()
                    p.mouse.move(*end,steps=12)
                    p.mouse.up()
                def point(selector):
                    b=p.locator(selector).bounding_box()
                    return b["x"]+b["width"]/2,b["y"]+b["height"]/2
                def old_plan():
                    with store.read() as db:
                        return goals_plans.get_goal_detail(db, old['id'])
                drag('[data-phase=web] .gc-port.out',point('[data-task=yt] .gc-card'))
                expect(p.locator('.gc-wire-editor')).to_contain_text('筛选公开视频')
                shot('link-preview')
                act('link')
                expect(p.locator('.gc-wire-editor')).to_have_count(0)
                assert old_plan()['nodes'][1]['deps']==['site']
                def click_link(source,target):
                    edge=p.locator(f'path.gc-hit[data-from="{source}"][data-to="{target}"]')
                    x,y=edge.evaluate('''e=>{const p=e.getPointAtLength(e.getTotalLength()/2).matrixTransform(e.getScreenCTM());return [p.x,p.y]}''')
                    p.mouse.click(x,y)
                click_link('yt','audio')
                expect(p.locator('.gc-wire-editor')).to_contain_text('收集多语证据')
                act('cancelWire')
                click_link('site','yt')
                act('unlink')
                expect(p.locator('.gc-wire-editor')).to_have_count(0)
                assert old_plan()['nodes'][1]['deps']==[]
                click_link('site','sitecheck')
                act('split')
                p.fill('#gcNewName','初步核验')
                act('place')
                expect(p.locator('.gc-card')).to_have_count(7)
                assert old_plan()['nodes'][3]['deps']==[old_plan()['nodes'][-1]['id']]
                shot('after-split')
                view=p.locator('.gc-view').bounding_box()
                drag('[data-phase=web] .gc-port.out',(view['x']+view['width']-100,view['y']+view['height']-100))
                p.fill('#gcNewName','补充证据')
                act('place')
                expect(p.locator('.gc-card')).to_have_count(8)
                assert old_plan()['nodes'][-1]['deps']==['site']
                p.mouse.dblclick(view['x']+35,view['y']+view['height']-60)
                p.fill('#gcNewName','独立事项')
                act('place')
                expect(p.locator('.gc-card')).to_have_count(9)
                assert not old_plan()['tasks']
                act('scope','video')
                act('minus')
                current_zoom=p.locator('.gc-zoom').inner_text()
                p.reload()
                expect(p.locator('.gc-card')).to_have_count(9)
                expect(p.locator('[data-stage=video]')).to_have_class('gc-stage picked')
                expect(p.locator('.gc-zoom')).to_have_text(current_zoom)
                act('more')
                act('tree')
                expect(p.locator('#bgtTreeBoard')).to_be_visible()
                p.locator('#bgt-node-site').click()
                # A second tab may change the shared last-page preference before reload.
                p.evaluate("()=>localStorage.setItem(NAV_STATE_KEY,JSON.stringify({page:'schedules'}))")
                p.reload()
                expect(p.locator('#bgtRpNodeView')).to_contain_text('核对官方网站')
                expect(p.locator('.bgt-rp-composer .bgt-quick-chips')).to_have_count(0)
                p.locator('[data-cmd=botgoalrptab][data-key=feed]').click()
                page=ctx.new_page()
                page.set_viewport_size({'width':1080,'height':460})
                cards=[(35,192,"Define ICP"),(380,70,"Website leads"),(380,317,"Video channels"),(760,192,"Merge and dedupe")]
                page.set_content("""<style>body{margin:0;background:#f2f5fb}svg{font:600 23px Arial;fill:#24304f}</style><svg width="1080" height="460"><defs><marker id="arr" refX="10" refY="5" orient="auto-start-reverse" markerWidth="10" markerHeight="10"><path d="M0 0L10 5L0 10" fill="#38598e"/></marker></defs>"""+''.join(f'<rect x="{x}" y="{y}" height="76" width="255" fill="#fff" stroke="#89a0c3" stroke-width="2" rx="14"/><text x="{x+127}" y="{y+46}" text-anchor="middle">{t}</text>' for x,y,t in cards)+''.join(f'<path d="{path}" fill="none" stroke="#38598e" stroke-width="2.5" marker-end="url(#arr)"/>' for path in ["M290 230H335V108H378","M290 230H335V355H378","M635 108H698V230H758","M635 355H698V230H758"])+"</svg>")
                png=page.screenshot()
                page.close()
                data64=base64.b64encode(png).decode()
                event='''([type,b64])=>{
                  const dt=new DataTransfer();
                  dt.items.add(new File([Uint8Array.from(atob(b64), c=>c.charCodeAt(0))],'diagram.png',{type:'image/png'}));
                  const e=type==='drop'?new DragEvent(type,{bubbles:true,dataTransfer:dt,cancelable:true}):
                    new ClipboardEvent(type,{bubbles:true,clipboardData:dt,cancelable:true});
                  document.querySelector(type==='drop'?'#agentForm':'#agentInput').dispatchEvent(e);
                }'''
                p.fill('#agentInput','只分析这张流程图，暂时不修改。')
                p.evaluate(event,['paste',data64])
                expect(p.locator('.composer-att-item')).to_have_count(1)
                p.reload()
                expect(p.locator('#bgtTreeBoard')).to_be_visible()
                expect(p.locator('.composer-att-item')).to_have_count(1)
                expect(p.locator('#agentInput')).to_have_value('只分析这张流程图，暂时不修改。')
                shot('tree-attachment')
                act('view')
                expect(p.locator('.composer-att-item')).to_have_count(1)
                expect(p.locator('#agentInput')).to_have_value('只分析这张流程图，暂时不修改。')
                p.evaluate('(id)=>openBotGoalTree(id)',gid)
                expect(p.locator('.composer-att-item')).to_have_count(0)
                expect(p.locator('#agentInput')).to_have_value('')
                p.evaluate('(id)=>openBotGoalTree(id)',old['id'])
                expect(p.locator('.composer-att-item')).to_have_count(1)
                act('more')
                act('tree')
                mock_api=dict(kind='api',provider_cfg=dict(id='test'),supports_vision=True)
                def respond(op,reply):
                    diagram=dict(operation=op,reply=reply,tasks=[
                        dict(id=str(i),title=t,deps=d) for i,(t,d) in enumerate([
                            ('Define ICP',[]),('Website leads',['0']),('Video channels',['0']),('Merge and dedupe',['1','2'])])])
                    return {'choices':[{'message':{'content':json.dumps(diagram)}}]}
                with patch('workbench.line_routing._resolve_routing_engine',return_value=mock_api),patch(
                        'workbench.providers.call_provider_chat',return_value=respond('discuss','两路来源并行。')) as call:
                    p.locator('#agentSend').click()
                    expect(p.locator('#bgtRpFeedView')).to_contain_text('两路来源并行。')
                    assert call.call_count==1
                assert len(old_plan()['nodes'])==9
                expect(p.locator('.bgt-v4-user-msg img')).to_have_count(1)
                p.evaluate(event,['drop',data64])
                expect(p.locator('.composer-att-item')).to_have_count(1)
                p.locator('.composer-att-rm').click()
                expect(p.locator('.composer-att-item')).to_have_count(0)
                p.evaluate("() => handleBotGoalCommand('botgoalcanvascreate','')")
                expect(p.locator('#agentForm[data-goal-start]')).to_be_visible()
                p.evaluate(event,['paste',data64])
                expect(p.locator('.composer-att-item')).to_have_count(1)
                shot('chat-create-paste')
                p.reload()
                expect(p.locator('#agentForm[data-goal-start]')).to_be_visible()
                expect(p.locator('.composer-att-item')).to_have_count(1)
                with patch('workbench.line_routing._resolve_routing_engine',return_value=mock_api),patch(
                        'workbench.providers.call_provider_chat',return_value=respond('append_workflow','两路汇合去重。')) as call:
                    # Drop the first successful HTTP response after the server committed it.
                    p.evaluate('''()=>{
                        const original=window.fetch;
                        window.fetch=async(...args)=>{
                            const res=await original(...args);
                            if(String(args[0]).endsWith('/api/goal/pm-chat') && res.ok){
                                window.fetch=original;
                                window.dropped=true;
                                throw new TypeError('response lost');
                            }
                            return res;
                        }
                    }''')
                    p.locator('#agentSend').click()
                    p.wait_for_function("()=>window.dropped && !botGoalsState.pmBusy")
                    expect(p.locator('.composer-att-item')).to_have_count(1)
                    p.locator('#agentSend').click()
                    expect(p.locator('.gchat-stage').first).to_be_visible()
                    p.locator('.gchat-map [data-j=canvas]:visible').first.click()
                    expect(p.locator('.gc-card')).to_have_count(4)
                    assert call.call_count==1
                expect(p.locator('path.gc-hit')).to_have_count(4)
                new_id=p.evaluate("() => botGoalsState.activeGoalId")
                with store.read() as db:
                    fresh=goals_plans.get_goal_detail(db,new_id)
                    assert not fresh['tasks'] and fresh['status']=='planning'
                    assert all(m['owner_type']=='me' for m in fresh['milestones'])
                p.reload()
                p.wait_for_function("() => Boolean(data?.tasks)")
                expect(p.locator('.gc-card')).to_have_count(4)
                assert p.evaluate('()=>botGoalsState.activeGoalId')==new_id
                act('tab','feed')
                expect(p.locator('.bgt-v4-user-msg img')).to_have_count(1)
                p.locator('.gchat-map [data-j=canvas]:visible').first.click()
                shot('chat-canvas')
                act('check')
                p.reload()
                expect(p.locator('[data-act=finalize]')).to_be_visible()
                with store.read() as db:
                    assert not goals_plans.get_goal_detail(db,new_id)['tasks']
                act('tab','tasks')
                act('task',fresh['nodes'][0]['id'])
                click('botgoaldeletenode')
                expect(p.locator('.gc-frame')).to_have_count(3)
                p.fill('#agentInput','请说明整个专项')
                p.locator('#agentInput').press('Enter')
                expect(p.locator('#bgtRpFeedView')).to_contain_text('已收到')
                assert not pm.call_args.args[0]['focus']
                with store.read() as db:
                    fresh=goals_plans.get_goal_detail(db,new_id)
                # A missing goal must not be replaced with another goal on the same line.
                with store.tx() as db:
                    goals_plans.goal_action(db,dict(id=new_id,action='delete',revision=fresh['revision']))
                p.reload()
                p.wait_for_function("()=>navStateRestored && botState.loaded")
                assert p.evaluate("()=>botState.rightMode!=='goal' && !botGoalsState.activeGoalId")
                p.evaluate("()=>{page='schedules';render()}")
                p.reload()
                p.wait_for_function("()=>data && page==='schedules'")
                p.evaluate("()=>{page='workflow';myWorkflowsState.viewMode='list';render()}")
                p.reload()
                p.wait_for_function("()=>data && page==='workflow' && myWorkflowsState.viewMode==='list'")
                assert not errors,errors
                print('Goal canvas UI PASS')
            except Exception:
                shot('error')
                print('errors',errors,'body',p.locator('body').inner_text()[-640:])
                raise
            finally:
                ctx.close()
                if not endpoint:browser.close()
                srv.shutdown()


if __name__=='__main__':
    verify()
