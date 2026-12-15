'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = name => fs.readFileSync(path.join(__dirname, '..', 'static', name), 'utf8');

function workspace(saved) {
  const prefs = new Map([['apliot_locale', saved]]);
  const ctx = vm.createContext({
    localStorage: {getItem: k => prefs.get(k), setItem: (k,v) => prefs.set(k,v)},
    document: {documentElement: {}, querySelectorAll: () => []}
  });
  vm.runInContext(source('i18n.js'), ctx);
  return ctx;
}

test('display labels follow saved and server preferences, leaving unknown text alone', () => {
  const { ApliotI18n: lang, document } = workspace('en');
  assert.equal(document.documentElement.lang, 'en');
  assert.equal(lang.label('执行中'), 'Running');
  assert.equal(lang.label('项目计划-测试'), '项目计划-测试');
  assert.equal(lang.label('constructor'), 'constructor');
  lang.syncFromServer('zh-CN');
  assert.equal(lang.label('执行中'), '执行中');
  assert.equal(document.documentElement.lang, 'zh-CN');
  lang.setLocale('en');
  assert.equal(lang.t('settings.languageUpdated', {label:'English'}), 'Language switched to English');
  assert.equal(lang.t('not.defined', {}, 'Visible fallback'), 'Visible fallback');
  assert.equal(lang.resolveLocale('unsupported'), 'zh-CN');
});

test('translated status badges follow task state without changing a user title', () => {
  const ctx = workspace('en');
  const app = source('app.js');
  vm.runInContext(app.slice(0,app.indexOf('function extractTaskSummaryFallback')),ctx);
  const task = {title:'已完成',status:'waiting',reason:'agent_question'};
  assert.equal(ctx.getTaskStatusLabel(task), 'Needs answer');
  assert.equal(ctx.getTaskStatusLabel({...task,status:'done',background_activity:{state:'live'}}), 'Tracking');
  ctx.ApliotI18n.setLocale('zh-CN');
  assert.equal(ctx.getTaskStatusLabel(task), '等你回答');
  assert.equal(task.title, '已完成');
});

test('annotation language is explicitly selected and defaults to Chinese', () => {
  const {buildAnnotatorScript} = require('../desktop/electron/annotator_inject.js');
  const run = locale => {
    const elements = [];
    const make = () => {
      const el = {style:{},classList:{add(){},remove(){}},append(){},setAttribute(){},addEventListener(){}};
      elements.push(el);
      return el;
    };
    const document = {createElement:make,documentElement:{appendChild(){}},addEventListener(){}};
    const window = {addEventListener(){}};
    const code = buildAnnotatorScript('demo',locale);
    vm.runInNewContext(code,{document,window});
    return elements.find(e=>e.id==='veecoAnnInput').placeholder;
  };
  assert.equal(run('en'),'Add a note…');
  assert.equal(run(undefined),'添加批注…');
});
