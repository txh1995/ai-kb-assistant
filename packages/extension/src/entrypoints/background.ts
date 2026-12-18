export default defineBackground(() => {
  // 点击工具栏图标时打开侧边栏
  browser.action.onClicked.addListener((tab) => {
    if (tab.id !== undefined) {
      void browser.sidePanel.open({ tabId: tab.id });
    }
  });
});
