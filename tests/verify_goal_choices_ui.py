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
    compute=goals_plans.compute_goal_pm_chat_turn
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
                titles=['种子画像与规则','分渠道采集与清洗','首批建连与复盘','按效果扩大规模']
                names=['核验近期付费场景','确认历史排除名单','检索相似创作者','清洗与去重','复核公开联系入口','核对发件账号','审批首批名单与文案','处理首批意向回复','核对渠道转化','确定每周触达额度','跨周去重']
                nodes=[dict(id='m'+str(i),phase_id='p'+str(k),title=name,
                    body='仅处理样本，不外发',criteria='每轮核对',deps=['m'+str(i-1)] if i else [],
                    owner_type='me' if i==6 else 'agent') for i,k in enumerate([0,0,1,1,1,1,2,2,2,3,3]) for name in [names[i]]]
                phases=[dict(id='p'+str(i),title=x) for i,x in enumerate(titles)]
                proposals=[dict(question='用什么数据找相似客户？',options=['近 7 天付费客户','CRM 成交客户','已获授权的名单'],reason='按近期付费客户去重，可减少历史偏差。'),
                    dict(question='首轮优先验证哪个渠道？',options=['YouTube','独立官网','两路并行'],reason='先验证有公开视频和商务入口的频道。'),
                    dict(question='首批核验多少个候选？',options=['20 个','50 个','100 个'],reason='先小范围核对匹配质量，再决定是否扩大。')]
                from threading import Event
                release=Event()
                def planner(ctx):
                    if ctx["action"]=="answer_plan":
                        release.wait(12)
                        return dict(operation="replace_plan",phases=phases,reply='已按你的选择调整。',milestones=[dict(n,title='核验 36 个独立官网') if i==2 else n for i,n in enumerate(nodes)])
                    if ctx["action"]=="clarify_plan":
                        choices=[dict(proposals[0],explicit=True),*proposals[1:]]
                        return dict(operation="discuss",decisions=choices,reply="请确认这几项。")
                    return dict(operation='replace_plan',title="Lookalike 创作者外联",phases=phases,milestones=nodes,reply='先验证可联系率，再逐批扩量。\n\n1. 画像准备\n2. 采集清洗\n3. 执行复盘\n4. 持续扩量',decisions=proposals)
                pm.side_effect=planner
                p.fill('#agentInput','按付费客户画像找相似创作者，建连 10 万人。')
                p.locator('#agentInput').press('Enter')
                expect(p.locator('.gchat-stage')).to_have_count(4)
                expect(p.locator('.gchat-original li').first).not_to_be_visible()
                expect(p.locator('.gchat-option.picked')).to_have_count(0)
                assert not p.evaluate('()=>_isBotRightPanelOpen()')
                expect(p.locator('.gchat-sf-step')).to_have_count(3)
                expect(p.locator('.gchat-sf-counter')).to_contain_text('第 1 / 3 题')
                expect(p.locator('.gchat-option.picked')).to_have_count(0)
                assert not p.evaluate('()=>_isBotRightPanelOpen()')
                expect(p.locator('.gchat-option[aria-pressed=true] .gchat-mark')).to_have_count(0)
                expect(p.locator('.gchat-picks')).to_have_count(1)
                shot('decisions-step1')
                # Picking Q1 option auto-advances immediately to Q2!
                p.locator('.gchat-option').first.click()
                expect(p.locator('.gchat-sf-counter')).to_contain_text('第 2 / 3 题')
                expect(p.locator('.gchat-sf-step').nth(0)).to_have_class('gchat-sf-step is-done')
                expect(p.locator('.gchat-field .gchat-option').first).to_contain_text('推荐')
                shot('decisions-step2')
                # Picking Q2 preset auto-advances immediately to Q3!
                p.locator(".gchat-field").get_by_text("独立官网",exact=True).click()
                expect(p.locator('.gchat-sf-counter')).to_contain_text('第 3 / 3 题')
                expect(p.locator('.gchat-sf-step.is-done')).to_have_count(2)
                # Custom option stays on Q3, focuses input, then advances to confirmation summary
                p.locator(".gchat-field").get_by_text("自定义",exact=True).click()
                expect(p.locator('[data-custom="2"]')).to_be_focused()
                p.locator('[data-custom="2"]').fill("36 个 · 先核对 <A>")
                p.locator('[data-act="stepNext"]').click()
                expect(p.locator('.gchat-sf-counter')).to_contain_text('已选 3 / 3 项')
                expect(p.locator('.gchat-sf-summary .gchat-sf-sum-row')).to_have_count(3)
                expect(p.locator('.gchat-sf-summary')).to_contain_text('独立官网')
                expect(p.locator('.gchat-sf-summary')).to_contain_text('36 个 · 先核对 <A>')
                shot('decisions-review')
                p.fill('#agentInput','保留待发内容')
                p.locator('[data-act=answer]').click()
                answers=p.locator('.gchat-answers')
                def check_answers():
                    expect(answers.locator('dt')).to_have_text([q['question'] for q in proposals])
                    expect(answers.locator('dd')).to_have_text([proposals[0]['options'][0],proposals[1]['options'][1],'36 个 · 先核对 <A>'])
                    assert answers.evaluate("""list=>{
                      const rows=[...list.children];
                      return rows.every((row,i)=>{
                        const [q,a]=row.children;
                        return q.getBoundingClientRect().bottom<=a.getBoundingClientRect().top &&
                          getComputedStyle(q).color!==getComputedStyle(a).color &&
                          (!i || row.getBoundingClientRect().top-rows[i-1].getBoundingClientRect().bottom>=10);
                      }) && list.scrollWidth<=list.clientWidth+1;
                    }""")
                check_answers()
                release.set()
                expect(p.locator('.gchat-reply').last).to_contain_text('已按你的选择调整')
                check_answers()
                answers.locator('..').screenshot(path=str(out/'progress-answers.png'))
                expect(p.locator('#agentInput')).to_have_value('保留待发内容')
                assert '36 个' in pm.call_args.args[0]["text"] and '独立官网' in pm.call_args.args[0]["text"]
                expect(p.locator('.gchat-decide')).to_have_count(0)
                act('clarify')
                expect(p.locator('.gchat-option.picked')).to_have_count(0)
                expect(p.locator('[data-act=answer]')).to_have_text('全部先跳过')
                act('answer')
                expect(p.locator('.gchat-picks')).to_have_count(0)
                expect(p.locator('.gchat-sf-collapsed')).to_be_visible()
                act('unfold','0')
                expect(p.locator('#agentInput')).to_be_enabled()
                p.locator('.gchat-option').first.click()
                # Picking Q1 option advances to Q2 and reveals primary escape/next options
                expect(p.locator('.gchat-sf-step.is-done')).to_have_count(1)
                expect(p.locator('.gchat-sf-counter')).to_contain_text('第 2 / 3 题')
                expect(p.locator('[data-act=answer]')).to_contain_text('1/3')
                expect(p.locator('.gj-side,.gj-tabs,.gc-rail')).to_have_count(0)
                click('botgrouptogglerightpanel')
                expect(p.locator('.gc-context-head')).to_be_visible()
                expect(p.locator('.gj-side,.bgt-rail-tabs')).to_have_count(0)
                act('overview')
                assert not p.evaluate('()=>_isBotRightPanelOpen()')
                act('more')
                p.locator('#apPopover [data-j=canvas]').click()
                expect(p.locator('.gc-view')).to_be_visible()
                expect(p.locator('#agentInput')).to_have_count(1)
                expect(p.locator('#botTaskPanel #agentInput')).to_have_count(0)
                assert not p.evaluate('()=>_isBotRightPanelOpen()')
                shot('canvas-center')
                assert p.evaluate("()=>{const b=document.querySelector('.gc-shell').getBoundingClientRect(), f=document.querySelector('#agentForm').getBoundingClientRect();return Math.abs(b.left+b.right-f.left-f.right)<4}")
                shot('canvas-center')
                act('more')
                p.locator('#apPopover [data-j=open]').click()
                p.locator('[data-j=section][data-key=chat]').click()
                p.set_viewport_size({'width':390,'height':844})
                p.evaluate("()=>applyTheme('light')")
                expect(p.locator('.gchat-decide')).to_be_visible()
                assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                shot('choices-mobile')
                assert p.locator('.gchat-picks').first.evaluate('''el=>{
                    const boxes=[...el.children].map(n=>n.getBoundingClientRect());
                    return boxes.every((b,i)=>b.width<=el.clientWidth+1 && (!i || b.top>=boxes[i-1].bottom));
                }''')
                # Exercise saved preferences across conversation, reload, removal and manual review.
                def discussion(ctx):
                    if ctx["action"]=="review_changes":
                        return compute(ctx)
                    note={"kind":"constraint","quote":"只用公开资料","tasks":["m10"]}
                    with patch.dict(os.environ,{"APLIOT_AGENT_MODE":"auto"}), patch.object(
                            goals_plans,"_goal_model_text",return_value=json.dumps({
                                "operation":"discuss","reply":"已记录","preferences":[note]})):
                        return compute(dict(ctx,fast_provider_cfg={"model":"fixture"}))
                pm.side_effect=discussion
                p.fill('#agentInput','最终复盘只用公开资料')
                p.locator('#agentInput').press('Enter')
                expect(p.locator('.gchat-status-strip [data-key=checks]')).to_contain_text('偏好 1')
                p.locator('.gchat-status-strip [data-key=checks]').click()
                expect(p.locator('.gchat-note')).to_have_count(1)
                expect(p.locator('.gchat-note')).to_contain_text('只用公开资料')
                expect(p.locator('.gchat-note')).to_have_attribute("title","跨周去重 · 只用公开资料")
                p.locator('#botTaskPanel .gc-context-head button').click()
                p.reload()
                p.locator('.gchat-status-strip [data-key=checks]').click()
                expect(p.locator('.gchat-note')).to_have_count(1)
                p.locator('.gchat-note button').click()
                expect(p.locator('.gchat-note')).to_have_count(0)
                p.locator('#botTaskPanel .gc-context-head button').click()
                check_answers()
                answers.locator('..').screenshot(path=str(out/'progress-answers-mobile.png'))
                expect(p.locator('.gchat-status-strip [data-key=reviewCtx]')).to_contain_text('未检查')
                assert pm.call_args.args[0]["action"]=="review_changes"
                assert pm.call_args.args[0]["draft_notes"]["retired"]==["只用公开资料"]
                assert p.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
                with store.read() as db:
                    assert db.execute('select count(*) from tasks').fetchone()[0]==0
                # A response or error arriving after a host switch must not touch the new host.
                assert p.evaluate("""async()=>{
                  const original=api, peer=activePeerId;
                  const g=_bgtGetGoal(botGoalsState.activeGoalId);
                  const s=VeecoCanvas.state(g);
                  const calls=[];
                  try{
                    for(const fail of [false,true]){
                      activePeerId=peer;
                      api=async path=>{
                        calls.push(path);
                        activePeerId="other";
                        if(fail)throw new Error("stale response");
                        return {goal:{...g,id:"foreign-goal"}};
                      };
                      await GoalChat.decide(g,s,"clarify");
                    }
                    return !_bgtGetGoal('foreign-goal') && !botGoalsState.pmBusy &&
                      calls.length===2 && calls.every(path=>path==='/api/goal/pm-chat');
                  }finally{activePeerId=peer;api=original}
                }""")
                assert not errors, errors
                print('Goal decision UI PASS')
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
