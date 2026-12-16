"""Goal planning, live measurement, human progress and weekly controls over real HTTP."""
from pathlib import Path
import os
from workbench import artifacts, goal_progress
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
                from workbench import goal_journey
                def simulate(ctx,tasks,checks,measure):
                    return dict(examples={m['id']:dict(input='测试样本',output='模拟交接',check='检查重复',
                        result='ok') for m in tasks},advice='核对样本后再放量。')
                def tap(name):
                    p.locator('[data-j="'+name+'"]:visible').first.click()
                with store.tx() as db:
                    titles=['付费内容分析','相似客群与渠道','获取与清洗','建连与跟进','监控与复盘']
                    names=['提取前三付费场景','明确原创与多语需求证据','核对商务入口与历史退订','本人复核首批名单与话术','按主体回收有效回复']
                    g=goals_plans.launch_goal(db,dict(title='YouTube 创作者外联',brief='每周根据近期付费客户的内容类型寻找相似创作者，按首次有效回复统计建连。',canvas=True,
                        mode='planning',line='personal',criteria=['交付留有依据的名单，外发需人工核准'],
                        phases=[dict(id='p'+str(i),title=x) for i,x in enumerate(titles)],
                        milestones=[dict(id='m'+str(i),phase_id='p'+str(i),title=x,body='按本轮授权样本核验，不外发。',
                         criteria=['去重后给出场景占比及样本依据','保留正反例，区分相似和购买意愿','排除重复与退订对象，交接可联系名单','仅限本次核准的名单和文案','独立统计送达与有效回复'][i],
                         playbook=dict(method='先核对直接前置的版本，再按主体去重。',stop='发现重复时退回本批复核',test='20 个样本中至少 8 个符合要求'),
                         progress_plan=dict(mode="count",label="已核验客户",unit="人",target=50) if i==0 else dict(mode="auto"),
                         deps=['m'+str(i-1)] if i else [],owner_type='me' if i==3 else 'agent') for i,x in enumerate(names)]))['goal']
                gid=g["id"]
                p.evaluate("() => applyTheme('dark')")
                p.evaluate('(gid)=>openBotGoalTree(gid)',gid)
                expect(p.locator('.gchat-stage')).to_have_count(5)
                act('more')
                p.locator('#apPopover [data-j=open]').click()
                expect(p.locator('.gj-phase')).to_have_count(5)
                assert not p.evaluate('()=>_isBotRightPanelOpen()')
                act('overview')
                expect(p.locator('.gj-side')).to_be_visible()
                shot('journey-plan')
                p.locator('.gj-phase').nth(2).click()
                expect(p.locator('.gj-split')).to_contain_text('按主体去重')
                shot('journey-detail')
                with patch.object(goal_journey,'_simulation',side_effect=simulate):
                    tap('local')
                    tap('run')
                    expect(p.locator('.gj-trial details')).to_have_count(1)
                    tap('full')
                    tap('run')
                    expect(p.locator('.gj-trial details')).to_have_count(5)
                    shot('journey-trial')
                with store.read() as db:
                    assert db.execute("SELECT count(*) FROM tasks").fetchone()[0]==0
                    assert len(goal_journey.detail(db,gid)['runs'])==2
                p.locator('[data-j=section][data-key=events]').click()
                expect(p.locator('.gj-scroll')).to_contain_text('试跑记录')
                p.locator('[data-j=section][data-key=overview]').click()
                p.locator('.gj-side [data-act=check]').click()
                act('finalize')
                p.wait_for_function('() => _bgtGetGoal(botGoalsState.activeGoalId).status==="active"')
                expect(p.locator('.gj-side')).to_contain_text('提取前三付费场景')
                with store.tx() as db:
                    job=claim(db,{'codex','claude','antigravity','deepseek','local'})
                    assert job
                    contract=goal_progress.worker_contract(db,job)
                    ws=artifacts.task_workspace(store.root,job['line'],job['id'])
                    (ws/contract['file']).write_text('{"value":17}')
                expect(p.locator('.gj-side')).to_contain_text('17 / 50',timeout=12500)
                shot('journey-running')
                p.locator('[data-j=section][data-key=ledger]').click()
                expect(p.locator('.gj-scroll')).to_contain_text('正式进度')
                p.set_viewport_size({'width':390,'height':844})
                p.evaluate("()=>{applyTheme('light');botState.mobileRailOpen=false;render()}")
                shot('journey-mobile')
                assert p.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
                p.set_viewport_size({'width':1440,'height':910})
                with store.tx() as db:
                    db.execute("UPDATE tasks SET status='done' WHERE id=?",(job["id"],))
                    (ws/'sample.csv').write_text("ID,ref,valid,action_id\n1,a,Y,k\n1,b,Y,l\n3,c,Y,m\n")
                    artifacts.scan_and_sync_artifacts(db,store.root,job["line"],job["id"])
                p.evaluate('(id)=>loadBotGoalDetail(id)',gid)
                p.locator('.gj-scroll details').first.locator('summary').click()
                tap('sample')
                for col,v in dict(identity='ID',contact='ref',eligible='valid',eligible_yes='Y').items():
                    p.fill('[data-col="'+col+'"]',v)
                tap('verify')
                expect(p.locator('.gj-trial')).to_contain_text('33.3%')
                expect(p.locator('.gj-trial')).to_contain_text('重复 2')
                shot('journey-duplicate')
                p.locator('.gj-trial [data-j=sample]').click()
                expect(p.locator('.gj-policy [value=undecided]')).to_be_checked()
                p.locator('.gj-policy [value=per_action]').check()
                expect(p.locator('[data-action-id]')).to_be_visible()
                tap('verify')
                expect(p.locator('[data-action-id]')).to_be_focused()
                p.fill('[data-action-id]', 'action_id')
                shot('trial-rules')
                tap('verify')
                expect(p.locator('.gj-trial')).to_contain_text('100%')
                expect(p.locator('.gj-trial')).to_contain_text('纳入的独立主体 2')
                expect(p.locator('.gj-trial')).not_to_contain_text('重叠待判')
                shot('trial-checked')
                assert not errors,errors
                print("Journey UI PASS")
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
