"""Real HTTP and deterministic replies for the main Goal conversation."""
from pathlib import Path
import os
import json
import tempfile
from threading import Thread
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
from workbench.server import handler
from workbench import bot_hub, goals_plans, providers
from workbench.store import Store, now, digest


def verify():
    compute = goals_plans.compute_goal_pm_chat_turn
    out = Path(os.environ.get('APLIOT_UI_SCREENSHOTS', tempfile.gettempdir()))
    out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {
        'APLIOT_AGENT_MODE':'local','APLIOT_DISABLE_LARK_PROBE':'1','APLIOT_DISABLE_REMOTE_ACCESS':'1',
        'APLIOT_DISABLE_UPDATE_CHECK':'1','APLIOT_BROWSER_POOL_DIR':str(Path(root)/'profiles')
    }),patch.object(goals_plans,'compute_goal_pm_chat_turn',return_value={}) as pm:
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
                from threading import Event
                wait, retest = Event(), Event()
                polls=[]
                p.on('request',lambda r:polls.append(r.post_data_json) if r.url.endswith('/pm-chat/progress') else None)
                titles=['付费内容分析','相似客群与渠道','获取与清洗','建连与跟进','监控与复盘']
                names=['提取前三付费场景','校准相似信号','采集 YouTube 候选','清洗与分级','人工审核名单与文案','按主体回收回复']
                nodes=[dict(id='m'+str(i),phase_id='p'+str(k),title=name,
                         body='按授权范围核验。',criteria='记录来源与交接结果',deps=['m'+str(i-1)] if i else [],
                         owner_type='me' if i==4 else 'agent') for i,(name,k) in enumerate(zip(names,[0,1,2,2,3,4]))]
                def delayed(ctx):
                    if ctx['action']=='draft_plan':
                        assert ctx["auto_review"]
                        tasks=[dict(n,playbook={"input":"候选","method":"人工抽查","output":"名单",
                             "test":"核对来源","resource":"创作者库","stop":"无授权"}) for n in nodes]
                        steps=[dict(id=n["id"],requires=n["deps"],input="重复样本",output="去重名单",
                                    check="重复账号只保留一次",result="ok",
                                    path="YouTube 公开频道页" if n["id"]=="m2" else "创作者库",action="人工抽查",
                                    basis="assumed" if n["id"]=="m2" else "derived",
                                    probe="核对来源") for n in tasks]
                        audit=dict(steps=steps,counterexample="同一个频道同时出现在两份名单中。",
                                   observed="用频道 ID 合并为一条，不重复计数。")
                        revised=json.dumps(audit)
                        steps[2].update(result="revise",check="创作者库没有具体入口。",
                                        repair={"resource":"YouTube 公开频道页，未核实登录权限"})
                        first=dict(operation="replace_plan",title="YouTube 创作者外联",
                            reply="建议先从 YouTube 公开频道找相似创作者，名单和话术由你审核后再联系。",
                            phases=[dict(id="p"+str(i),title=x) for i,x in enumerate(titles)],
                            milestones=tasks,criteria=[dict(text="有效回复",verifier="原始回复",
                                                    anti_proxy="不计自动回复")],design_review=audit)
                        def model(*args):
                            if args[1] == goals_plans.design_review.RECHECK:
                                retest.wait(16)
                                return revised
                            wait.wait(16)
                            return json.dumps(first)
                        with patch.dict(os.environ,{"APLIOT_AGENT_MODE":"auto"}), patch.object(
                                goals_plans,"_goal_model_text",side_effect=model) as engine:
                            result=compute(dict(ctx,fast_provider_cfg={"model":"fixture"}))
                            assert engine.call_count==2
                            return result
                    if ctx['focus']==['m3']:
                        return dict(operation='replace_plan',title='YouTube 创作者外联',reply='已把 **清洗与分级** 改为先排除历史联系，再按主体去重。其他环节保持不变。',phases=[dict(id='p'+str(i),title=x) for i,x in enumerate(titles)],
                                    milestones=[dict(n,title='查重并排除历史联系') if n['id']=='m3' else n for n in nodes])
                    return dict(operation='discuss',reply='不会发送消息。')
                pm.side_effect=delayed
                p.emulate_media(reduced_motion='no-preference')
                p.fill('#agentInput','每周根据付费场景找相似的 YouTube 创作者，累计建连 10 万人。')
                p.locator('#agentInput').press('Enter')
                expect(p.locator('.gchat .gchat-work')).to_be_visible()
                expect(p.locator('#agentInput')).to_have_count(1)
                expect(p.locator('.bgt-head-actions button:visible')).to_have_count(0)
                thinking=p.locator('.gchat-work [data-glyph=think]')
                expect(thinking).to_be_visible()
                assert thinking.locator('.tg-main').evaluate("el=>el.getAnimations().length>0")
                p.emulate_media(reduced_motion='reduce')
                assert thinking.evaluate("el=>el.getAnimations({subtree:true}).length===0")
                p.emulate_media(reduced_motion='no-preference')
                clock=p.locator('[data-bgt-elapsed]')
                start=clock.inner_text()
                p.wait_for_function("s=>document.querySelector('[data-bgt-elapsed]')?.innerText!==s",arg=start)
                work=p.locator('.gchat-work')
                expect(work).to_contain_text('正在起草方案')
                expect(work).to_contain_text('已读取目标')
                expect(work.locator('.gchat-steps .gchat-step')).to_contain_text(['读取目标信息', '拆分阶段和任务'])
                assert set(polls[-1]) == {'request_id','watch_id','goal_id'}
                query=polls[-1]
                assert not p.evaluate("q=>api('/api/goal/pm-chat/progress',q).then(x=>x.phase)",dict(query,watch_id="stale"))
                shot('pending')
                work.screenshot(path=str(out/'progress-draft.png'))
                wait.set()
                expect(work).to_contain_text('正在重新检查方案')
                expect(work).to_contain_text('正在检查 6 项任务')
                expect(work.locator('.gchat-steps .gchat-step.is-done')).to_contain_text(['读取目标信息', '拆分阶段和任务'])
                work.screenshot(path=str(out/'progress-review.png'))
                retest.set()
                expect(p.locator('.gchat-stage')).to_have_count(5)
                expect(p.locator('.gchat-work')).to_have_count(0)
                assert p.evaluate("q=>api('/api/goal/pm-chat/progress',q)",query)=={}
                settled=len(polls)
                expect(p.locator('.gchat-reply .gchat-map')).to_have_count(1)
                expect(p.locator('#botTaskPanel #agentInput')).to_have_count(0)
                expect(p.locator('.gchat-dag')).to_have_count(0)
                expect(p.locator('.gchat-criteria-bar')).to_have_count(0)
                expect(p.locator('.gchat-status-strip')).to_be_visible()
                act('phaseInfo','p2')
                # Decoupled: phaseInfo expands inline list with stage quote & cross-stage nav, without opening right drawer
                expect(p.locator('#botTaskPanel')).to_have_count(0)
                expect(p.locator('.gchat-brief-head')).to_contain_text('获取与清洗')
                expect(p.locator('.gchat-brief .gchat-brief-row')).to_have_count(2)
                expect(p.locator('.gchat-brief')).to_contain_text('清洗与分级')
                expect(p.locator('.gchat-brief-foot')).to_contain_text('下一阶段')
                act('phaseTask','m3')
                expect(p.locator('#botTaskPanel .gchat-task-focus')).to_have_count(1)
                expect(p.locator('#botTaskPanel .gchat-tf-title')).to_contain_text('清洗与分级')
                expect(p.locator('#botTaskPanel .gchat-tf-pager')).to_contain_text('4/6')
                # Cross-stage drawer next advances seamlessly from stage 3 (m3) into stage 4 (m4)!
                p.locator('#botTaskPanel .gchat-tf-pager button').last.click()
                expect(p.locator('#botTaskPanel .gchat-tf-pager')).to_contain_text('5/6')
                expect(p.locator('#botTaskPanel .gchat-tf-title')).to_contain_text('人工审核名单与文案')
                act('phaseTask','m3')
                shot('stage-panel-dark')
                p.evaluate("()=>applyTheme('light')")
                shot('stage-panel-light')
                p.set_viewport_size({'width':390,'height':844})
                act('phaseTask','m3')
                expect(p.locator('#botTaskPanel.is-mobile-open')).to_be_visible()
                assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                shot('stage-panel-mobile')
                p.locator('#botTaskPanel .gc-context-head button').click()
                expect(p.locator('#botTaskPanel')).to_have_count(0)
                expect(p.locator('.gchat-brief')).to_be_visible()
                p.set_viewport_size({'width':1440,'height':900})
                p.evaluate("()=>applyTheme('dark')")
                act('phaseTask','m3')
                expect(p.locator('#botTaskPanel .gchat-task-focus')).to_have_count(1)
                act('graph')
                expect(p.locator('#botTaskPanel')).to_have_count(0)
                expect(p.locator('.gchat-brief')).to_have_count(0)
                expect(p.locator('.gchat-task')).to_have_count(6)
                expect(p.locator('.gchat .gj-tabs,.gchat-foot,.gj-side,.gc-rail')).to_have_count(0)
                expect(p.get_by_role("button", name="全屏流程图")).to_be_visible()
                assert p.locator('.gchat-map').bounding_box()['height'] < 245
                expect(p.locator('.gchat-dag path[d]')).to_have_count(5)
                assert p.locator('.gchat-dag').evaluate('''el=>{
                    const pos=id=>el.querySelector('[data-key="'+id+'"]').getBoundingClientRect();
                    return [...el.querySelectorAll('path')].every(p=>pos(p.dataset.from).right < pos(p.dataset.to).left)
                }''')
                expect(p.locator('.bgt-head-actions button:visible')).to_have_count(1)
                more=p.locator('.gchat-more:visible')
                expect(more.locator('svg')).to_be_visible()
                expect(more).to_have_text('')
                shot('reply')
                position=p.locator('.gchat-stream').evaluate('el=>{el.scrollTop=0;return el.scrollTop}')
                p.locator('.gchat-expand').click()
                expect(p.locator('.gc-draft')).to_be_visible()
                p.locator('.gc-bar [data-key=feed]').click()
                expect(p.locator('.gchat-stream')).to_be_visible()
                p.wait_for_function('y=>Math.abs(document.querySelector(".gchat-stream").scrollTop-y)<2',arg=position)
                expect(p.locator('.gchat-status-strip [data-key=reviewCtx]')).to_contain_text('已检查')
                expect(p.locator('.gchat-next [data-act=clarify]')).to_have_count(1)
                expect(p.locator('.gchat-status-strip [data-key=checks]')).to_contain_text('待验证')
                expect(p.locator('.gchat-status-strip [data-key=criteria]')).to_be_visible()
                expect(p.locator('.gchat-next [data-j=full]')).to_contain_text('再演练一次')
                p.locator('.gchat-status-strip [data-key=reviewCtx]').click()
                drawer=p.locator('#botTaskPanel .gchat-ctx-list')
                expect(drawer).to_be_visible()
                expect(drawer).to_contain_text('创作者库没有具体入口')
                expect(drawer).to_contain_text('频道 ID')
                expect(drawer).to_contain_text('YouTube 公开频道页')
                shot('review-expanded')
                act('overview')
                p.set_viewport_size({'width':390,'height':844})
                p.evaluate("()=>applyTheme('light')")
                p.locator('.gchat-status-strip [data-key=reviewCtx]').click()
                expect(p.locator('#botTaskPanel.is-mobile-open')).to_be_visible()
                assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                shot('review-mobile')
                p.locator('#botTaskPanel .gc-context-head button').click()
                p.set_viewport_size({'width':1440,'height':900})
                p.evaluate("()=>applyTheme('dark')")
                more.click()
                menu=p.locator('#apPopover.gchat-menu')
                expect(menu.get_by_role('menuitem')).to_have_count(5)
                expect(menu.locator('[data-j=open]')).to_be_focused()
                p.keyboard.press('ArrowDown')
                expect(menu.locator('[data-j=canvas]')).to_be_focused()
                shot('goal-menu')
                p.keyboard.press('Escape')
                expect(menu).to_have_count(0)
                expect(more).to_be_focused()
                more.click()
                p.keyboard.press('End')
                expect(menu.locator('[data-cmd=botgoaladdnodeopen]')).to_be_focused()
                p.keyboard.press('Enter')
                expect(menu).to_have_count(0)
                expect(p.locator('#bgtAddNodeTitleInput')).to_be_visible()
                click('botgoaladdnodeclose')
                def quote(kind,key):
                    if kind=='group':
                        act('phaseInfo',key)
                    else:
                        act('graph')
                    p.locator('[data-act=quote][data-kind="'+kind+'"][data-key="'+key+'"]:visible').click()
                    expect(p.locator('#agentInput')).to_be_focused()
                quote('group','p2')
                expect(p.locator('.gchat-focus')).to_contain_text('获取与清洗')
                p.fill('#agentInput','先排除已联系过的，再按主体去重。')
                quote('task','m3')
                expect(p.locator('.gchat-focus')).to_contain_text('清洗与分级')
                expect(p.locator('#agentInput')).to_have_value('先排除已联系过的，再按主体去重。')
                shot('quoted')
                assert settled == len(polls)
                p.reload()
                expect(p.locator('.gchat-focus')).to_contain_text('清洗与分级')
                expect(p.locator('#agentInput')).to_have_value('先排除已联系过的，再按主体去重。')
                p.locator('#agentInput').press('Enter')
                expect(p.locator('.gchat-old')).to_have_count(1)
                expect(p.locator('.gchat-status-strip [data-key=reviewCtx]')).to_contain_text('未检查')
                expect(p.locator('.gchat-status-strip [data-key=checks]')).to_contain_text('待确认')
                p.locator('.gchat-status-strip [data-key=checks]').click()
                expect(p.locator('#botTaskPanel .gchat-ctx-list')).to_contain_text('方案已改动')
                expect(p.locator('#botTaskPanel [data-act=recheck]')).to_be_visible()
                shot('ready-stale')
                act('overview')
                assert pm.call_args.args[0]['focus']==['m3']
                expect(p.locator('.gchat-focus')).to_have_count(0)
                expect(p.locator('.bgt-v4-user-msg .gchat-quoted')).to_contain_text('清洗与分级')
                quote('group','p2')
                expect(p.locator('.gchat-stage').first).to_be_visible()
                act('graph')
                expect(p.locator('.gchat-task[data-key=m3]')).to_contain_text('查重并排除历史联系')
                p.fill('#agentInput','这一步会外发吗？')
                p.locator('#agentSend').click()
                expect(p.locator('.gchat-thread')).to_contain_text('不会发送消息')
                assert pm.call_args.args[0]['focus']==['m2','m3']
                quote('group','p1')
                act('unquote')
                p.fill('#agentInput','整个目标呢？')
                p.locator('#agentInput').press('Enter')
                p.wait_for_function("()=>!botGoalsState.pmBusy")
                assert not pm.call_args.args[0]['focus']
                p.set_viewport_size({'width':390,'height':844})
                p.emulate_media(reduced_motion='reduce')
                p.evaluate("()=>applyTheme('light')")
                quote('group','p3')
                expect(p.locator('.gchat-focus')).to_be_visible()
                expect(p.locator('#agentInput')).to_be_visible()
                assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                p.locator('.gchat-map').scroll_into_view_if_needed()
                shot('quoted-mobile')
                more.click()
                expect(menu).to_be_visible()
                assert menu.evaluate('el=>el.getBoundingClientRect().right<=innerWidth')
                shot('goal-menu-mobile')
                p.locator('#agentInput').click()
                expect(menu).to_have_count(0)
                with store.read() as db:
                    assert db.execute('select count(*) from tasks').fetchone()[0]==0
                assert not errors,errors
                print('Goal message UI PASS')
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
