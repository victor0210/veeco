"""Real HTTP + canvas; use an isolated Store and deterministic planning responses."""
from pathlib import Path
import os
import tempfile
from threading import Thread
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
from workbench.server import handler
from workbench import bot_hub, goals_plans, providers
from workbench.store import Store, now, digest, claim, finish


def proposal(context):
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
                p.fill('#bgtCreateIntentInput','先和我讨论多路核验计划，不要外发。')
                shot('create')
                click('botgoalnewcanvas')
                expect(p.locator('.gc-card')).to_have_count(4)
                expect(p.locator('path.gc-hit')).to_have_count(3)
                with store.read() as db:
                    gid=db.execute('SELECT goal FROM goal_specs WHERE canvas=1').fetchone()[0]
                    assert db.execute('SELECT COUNT(*) FROM tasks WHERE id IN (SELECT id FROM candidates WHERE goal=?)',(gid,)).fetchone()[0]==0
                expect(p.locator('#bgtRpFeedView .a2ui-metric-grid')).to_be_visible()
                expect(p.locator('#bgtRpFeedView .bgt-rich li strong')).to_have_count(2)
                shot('plan')
                act('edit','web')
                p.fill('#gcEditTitle','核对官网来源和更新频率')
                p.fill('#gcEditBody','对照两个版本的更新日期。')
                shot('inline')
                act('saveEdit')
                expect(p.locator('[data-phase=web]')).to_contain_text('核对官网来源和更新频率')
                with store.read() as db:
                    assert goals_plans.get_goal_detail(db,gid)['nodes'][0]['body']=='对照两个版本的更新日期。'
                act('edit','video')
                act('pickEdit','audio')
                expect(p.locator('#gcEditTitle')).to_have_value('收集多语证据')
                act('cancelEdit')
                act('scope','video')
                expect(p.locator('.gc-row')).to_have_count(2)
                p.fill('#bgtRpGoalInput','这两个任务怎么分工？')
                p.locator('#bgtRpGoalInput').press('Enter')
                expect(p.locator('#bgtRpFeedView')).to_contain_text('已收到')
                expect(p.locator('#bgtRpFeedView .a2ui-callout')).to_contain_text('两路独立推进')
                assert pm.call_args.args[0]['focus']==['yt','audio']
                p.set_viewport_size({'width':390,'height':844})
                shot('mobile')
                expect(p.locator('#bgtRpGoalInput')).to_be_visible()
                p.set_viewport_size({'width':1440,'height':900})
                act('check');shot('start')
                act('finalize')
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
                for _ in range(16):
                    with store.tx() as db:
                        job=claim(db,{'codex','claude','antigravity','deepseek','local'})
                        if not job: break
                        finish(db, job, {'output':'已核验测试样例','pass':True})
                p.evaluate("() => loadBotGoalDetail(botGoalsState.activeGoalId)")
                act('tab','tasks')
                act('row','ok')
                click('botgoalnodedone')
                expect(p.locator('[data-act=finish]:visible')).to_be_visible()
                act('finish');shot('review')
                act('complete')
                expect(p.locator('.gc-bar')).to_contain_text('已验收')
                with store.read() as db:
                    assert goals_plans.get_goal_detail(db,gid)['status']=='done'
                with store.tx() as db:
                    old=goals_plans.launch_goal(db,dict(mode='planning',line='personal',title='Outreach 演示',scope='org'))
                    old_data=dict(goal_id=old['id'],text='保留 **用户原文**')
                    old_turn=proposal(dict(text='旧计划',action='draft_plan'))
                    old_turn['reply']='本轮共四个阶段。\n\n1. **目标画像与名单准备**：按公开证据整理需求。\n2. **渠道核验**：核实每个商务入口。\n3. **分批拟稿**：保留独立来源。\n4. **效果复盘**：等待真实回执。'
                    goals_plans.apply_goal_pm_chat_turn(db,old_data,old_turn)
                p.evaluate('(gid) => openBotGoalTree(gid)',old['id'])
                expect(p.locator('#bgtTreeBoard')).to_be_visible()
                expect(p.locator('#bgtRpFeedView .a2ui-metric-grid')).to_be_visible()
                expect(p.locator('#bgtRpFeedView li strong')).to_have_count(4)
                expect(p.locator('#bgtRpFeedView .bgt-v4-user-msg').last).to_have_text('保留 **用户原文**')
                p.wait_for_timeout(2600)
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
                expect(p.locator('.gc-card')).to_have_count(4)
                act('edit','web')
                expect(p.locator('#gcEditTitle')).to_have_value('核对官方网站')
                act('cancelEdit')
                def drag(start, end):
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
                drag('[data-phase=web] .gc-port.out',point('[data-phase=video] .gc-card'))
                act('target','yt')
                shot('link-preview')
                act('link')
                expect(p.locator('.gc-wire-editor')).to_have_count(0)
                assert old_plan()['nodes'][1]['deps']==['site']
                p.locator('.gc-link-label[data-from="web"][data-to="video"]').click()
                act('unlink')
                expect(p.locator('.gc-wire-editor')).to_have_count(0)
                assert old_plan()['nodes'][1]['deps']==[]
                p.locator('.gc-link-label[data-from="web"][data-to="audit"]').click()
                act('split')
                p.fill('#gcNewName','初步核验')
                act('place')
                expect(p.locator('.gc-card')).to_have_count(5)
                assert old_plan()['nodes'][3]['deps']==[old_plan()['nodes'][-1]['id']]
                shot('after-split')
                view=p.locator('.gc-view').bounding_box()
                drag('[data-phase=web] .gc-port.out',(view['x']+view['width']-100,view['y']+view['height']-100))
                p.fill('#gcNewName','补充证据')
                act('place')
                expect(p.locator('.gc-card')).to_have_count(6)
                assert old_plan()['nodes'][-1]['deps']==['site']
                p.mouse.dblclick(view['x']+35,view['y']+view['height']-60)
                p.fill('#gcNewName','独立事项')
                act('place')
                expect(p.locator('.gc-card')).to_have_count(7)
                assert not old_plan()['tasks']
                p.reload()
                p.wait_for_function("() => Boolean(data?.tasks)")
                p.evaluate("() => command('page','bot')")
                p.wait_for_selector('.bgt-rail-tabs')
                p.evaluate('(gid) => openBotGoalTree(gid)',old['id'])
                expect(p.locator('#bgtTreeBoard')).to_be_visible()
                act('view')
                expect(p.locator('.gc-card')).to_have_count(7)
                act('tree')
                expect(p.locator('#bgtTreeBoard')).to_be_visible()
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
