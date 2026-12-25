import '../../assets/global.css';
import { createApp } from 'vue';
import SidePanel from './SidePanel.vue';
import { installTooltips } from '../../lib/tooltip';

const app = createApp(SidePanel);
installTooltips(app);
app.mount('#app');
