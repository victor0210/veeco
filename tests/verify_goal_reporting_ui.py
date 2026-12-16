"""Goal planning, live measurement, human progress and weekly controls over real HTTP."""
from pathlib import Path
import os
import tempfile
from threading import Thread
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
from workbench.server import handler
from workbench import bot_hub, goals_plans, providers
from workbench.store import Store, now, digest, claim


def verify():
    out = Path(os.environ.get('APLIOT_UI_SCREENSHOTS', tempfile.gettempdir()))
    out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {
        'APLIOT_AGENT_MODE':'local','APLIOT_DISABLE_LARK_PROBE':'1','APLIOT_DISABLE_REMOTE_ACCESS':'1',
        'APLIOT_DISABLE_UPDATE_CHECK':'1','APLIOT_BROWSER_POOL_DIR':str(Path(root)/'profiles')
    }):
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
                from workbench import artifacts, goal_progress, task_todolist
                with store.tx() as db:
                    g=goals_plans.launch_goal(db,dict(title="YouTube 试点",mode='planning',line='personal',scope='org',
                        phases=[dict(id="p1",title="阶段 1 · 场景核验与频道筛选"),dict(id="p2",title="阶段 2 · 首批核对")],
                        milestones=[
                            dict(id="a",phase_id="p1",title="确认核验规则",owner_type="me"),
                            dict(id="b",phase_id="p1",title="YouTube · 采集与场景核验",flow="research",deps=["a"]),
                            dict(id="c",phase_id="p1",title="清洗与分级",deps=["b"]),
                            dict(id="d",phase_id="p2",title="人工检查邮件模板",owner_type="me",deps=["a"],progress_plan=dict(mode='percent',label="模板覆盖率"))]))["goal"]
                gid=g['id']
                p.set_viewport_size({'width':1630,'height':950})
                p.evaluate("() => applyTheme('dark')")
                p.evaluate('(gid)=>openBotGoalTree(gid)',gid)
                p.locator('#bgt-node-b .gc-tree-edit').click()
                p.locator('[data-cmd=botgoalmeasure][data-key=count]').click()
                p.fill('[data-gr=label]','已核验频道')
                p.fill('[data-gr=unit]','个')
                p.fill('[data-gr=target]','50')
                shot('measure')
                click('botgoaladdnodesubmit')
                expect(p.locator('.bgt-editor')).to_have_count(0)
                with store.read() as db:
                    det=goals_plans.get_goal_detail(db,gid)
                    assert det['nodes'][1]['progress_plan']['target']==50,det['nodes'][1]
                act('view')
                act('more')
                click('botgoalrepeat')
                expect(p.locator('.gr-schedule')).to_be_visible()
                p.fill('#grInstructions','读取最新 7 天授权汇总，跳过已联系主体，不外发。')
                p.locator('[data-picker-trigger=grCounter]').click()
                p.locator('#apPopover [data-value=b]').first.click()
                p.fill('#grLimit','200')
                shot('weekly-setup')
                p.locator('[data-cmd=botgoalrepeat][data-key=enable]').click()
                expect(p.locator('.gr-schedule')).to_contain_text('专项启动后生效')
                p.locator('#close').click()
                act('check')
                expect(p.locator('.gc-review')).to_contain_text('已核验频道')
                act('finalize')
                expect(p.locator('.gr-section-need')).to_be_visible()
                act('row','a')
                click('botgoalnodedone')
                p.wait_for_function("()=>_bgtGetGoal(botGoalsState.activeGoalId).nodes[1].task_id")
                with store.tx() as db:
                    job=claim(db,{'codex','claude','antigravity','deepseek','local'})
                    assert job
                    cfg=goal_progress.worker_contract(db,job)
                    path=artifacts.task_workspace(store.root,job['line'],job['id'])/cfg['file']
                    task_todolist.save_todolist(db,job['id'],dict(items=[
                        dict(title='读取来源',status='done'),dict(title='核验首批频道',status='in_progress'),
                        dict(title='按信号分类',status='pending'),dict(title='交付名单',status='pending')]))
                p.evaluate("() => loadBotGoalDetail(botGoalsState.activeGoalId)")
                act('task','b')
                expect(p.locator('.gr-running')).to_contain_text('1 / 4')
                expect(p.locator('.gr-running')).to_contain_text('尚未上报')
                shot('fallback')
                path.write_text('{"value":17}')
                expect(p.locator('.gr-running')).to_contain_text('17 / 50',timeout=13000)
                expect(p.locator('.gc-frame[data-task=b]')).to_contain_text('17 / 50')
                shot('measure-live')
                if not p.evaluate('()=>_isBotRightPanelOpen()'):act('overview')
                act('tab','tasks')
                act('row','d')
                p.fill('#grValue','60')
                click('botgoalreport')
                expect(p.locator('.gr-need')).to_contain_text('60%')
                expect(p.locator('.gr-running')).to_contain_text('17 / 50')
                shot('intervene')
                click('botgoalrepeat')
                expect(p.locator('.gr-schedule')).to_contain_text('下次触发')
                shot('weekly-active')
                p.locator('[data-cmd=botgoalrepeat][data-key=pause]').click()
                expect(p.locator('.gr-schedule')).to_contain_text('已暂停')
                p.locator('[data-cmd=botgoalrepeat][data-key=resume]').click()
                expect(p.locator('.gr-schedule')).to_contain_text('下次触发')
                p.locator('[data-cmd=botgoalrepeat][data-key=stop]').click()
                expect(p.locator('.gr-schedule')).to_contain_text('已停止')
                p.locator('#close').click()
                p.evaluate("() => applyTheme('light')")
                shot('light')
                p.set_viewport_size({'width':390,'height':844})
                p.evaluate("()=>{botState.mobileRailOpen=true;render()}")
                shot('mobile-report')
                assert not errors,errors
                print('Reporting UI PASS')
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
