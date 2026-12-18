import './style.css';

const app = document.querySelector<HTMLDivElement>('#app')!;

app.innerHTML = `
  <div class="sidebar">
    <header class="topbar">
      <span class="title">deepseek-chat</span>
      <span class="actions">···</span>
    </header>
    <main class="chat">
      <p class="placeholder">侧边栏界面搭建中…</p>
    </main>
    <footer class="composer">
      <textarea placeholder="输入消息…" rows="2"></textarea>
      <button class="send" type="button">发送</button>
    </footer>
  </div>
`;
