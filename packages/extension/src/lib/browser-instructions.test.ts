import { describe, expect, it } from 'vitest';
import { parseBrowserInstructions } from './browser-instructions';

describe('parseBrowserInstructions', () => {
  it('把常见的直接操作步骤解析成动作列表', () => {
    const steps = parseBrowserInstructions(
      '打开 https://example.com\n在搜索框输入 报名流程 并点击搜索\n向下滚动\n返回上一页',
    );
    expect(steps?.map((step) => step.action)).toEqual([
      'navigate',
      'input',
      'click',
      'scroll',
      'back',
    ]);
    expect(steps?.[1]).toMatchObject({
      action: 'input',
      text: '搜索框',
      value: '报名流程',
    });
    expect(steps?.[2]).toMatchObject({ action: 'click', text: '搜索' });
    expect(steps?.[3]).toMatchObject({ action: 'scroll', text: 'down' });
  });

  it('支持悬停、下拉选择与按键', () => {
    const steps = parseBrowserInstructions('悬停 登录按钮\n选择 本科\n按回车');
    expect(steps).not.toBeNull();
    expect(steps?.map((step) => step.action)).toEqual(['hover', 'select', 'press']);
    expect(steps?.[1]).toMatchObject({ action: 'select', value: '本科' });
    expect(steps?.[2]).toMatchObject({ action: 'press', value: 'Enter' });
  });

  it('无法识别为直接指令时交给模型规划', () => {
    expect(parseBrowserInstructions('帮我总结一下这个页面并找找报名时间')).toBeNull();
  });

  it('引号内的连接词不会被误拆成多步', () => {
    const steps = parseBrowserInstructions('在搜索框输入「报名并缴费」并点击搜索');
    expect(steps?.map((step) => step.action)).toEqual(['input', 'click']);
    expect(steps?.[0]).toMatchObject({ action: 'input', value: '报名并缴费' });
  });

  it('「按XXX」不是按键时按点击解析', () => {
    const clickSteps = parseBrowserInstructions('按登录按钮');
    expect(clickSteps?.[0]).toMatchObject({ action: 'click', text: '登录按钮' });
    const pressSteps = parseBrowserInstructions('按 Tab');
    expect(pressSteps?.[0]).toMatchObject({ action: 'press', value: 'Tab' });
  });

  it('选择指令可以指定下拉框目标', () => {
    expect(parseBrowserInstructions('在城市选择北京')?.[0]).toMatchObject({
      action: 'select',
      text: '城市',
      value: '北京',
    });
    expect(parseBrowserInstructions('选择 城市 为 北京')?.[0]).toMatchObject({
      action: 'select',
      text: '城市',
      value: '北京',
    });
    expect(parseBrowserInstructions('选择 本科')?.[0]).toMatchObject({
      action: 'select',
      value: '本科',
    });
  });
});
