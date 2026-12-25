import '../../assets/global.css';
import { createApp } from 'vue';
import HistoryPage from './HistoryPage.vue';
import { installTooltips } from '../../lib/tooltip';

const app = createApp(HistoryPage);
installTooltips(app);
app.mount('#app');
